"""Envelope encryption with an external KMS.

At-rest encryption on Databricks/Snowflake is provided by the platform (customer-managed keys
via AWS KMS / Azure Key Vault / GCP KMS). This module adds field-level envelope encryption for
CUI or when the row must travel outside the platform (exports, inter-agency shares).

Scheme:
  - AES-256-GCM data key generated per record or per batch
  - Data key wrapped by a KMS-managed CMK (envelope)
  - Ciphertext packages the wrapped key, IV and AEAD tag; format-preserving via base64
"""
from __future__ import annotations

import base64
import os
from dataclasses import dataclass
from typing import Callable

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


@dataclass
class EncryptedPayload:
    ciphertext: bytes
    iv: bytes
    wrapped_key: bytes
    kms_key_id: str

    def to_b64(self) -> str:
        import json
        return base64.b64encode(json.dumps({
            "c": base64.b64encode(self.ciphertext).decode(),
            "i": base64.b64encode(self.iv).decode(),
            "k": base64.b64encode(self.wrapped_key).decode(),
            "id": self.kms_key_id,
        }).encode()).decode()

    @classmethod
    def from_b64(cls, blob: str) -> "EncryptedPayload":
        import json
        data = json.loads(base64.b64decode(blob))
        return cls(
            ciphertext=base64.b64decode(data["c"]),
            iv=base64.b64decode(data["i"]),
            wrapped_key=base64.b64decode(data["k"]),
            kms_key_id=data["id"],
        )


class Encryptor:
    """Envelope encryption helper.

    Inject a KMS client (``kms_encrypt`` / ``kms_decrypt``) - this keeps the module cloud-agnostic.
    For AWS KMS, wire to ``boto3.client('kms').encrypt`` / ``decrypt`` callbacks.
    """

    def __init__(
        self,
        kms_key_id: str,
        kms_encrypt: Callable[[str, bytes], bytes],
        kms_decrypt: Callable[[str, bytes], bytes],
    ) -> None:
        self.kms_key_id = kms_key_id
        self._kms_encrypt = kms_encrypt
        self._kms_decrypt = kms_decrypt

    def encrypt(self, plaintext: str, aad: bytes | None = None) -> EncryptedPayload:
        data_key = AESGCM.generate_key(bit_length=256)
        iv = os.urandom(12)
        ct = AESGCM(data_key).encrypt(iv, plaintext.encode(), aad)
        wrapped = self._kms_encrypt(self.kms_key_id, data_key)
        return EncryptedPayload(ct, iv, wrapped, self.kms_key_id)

    def decrypt(self, payload: EncryptedPayload, aad: bytes | None = None) -> str:
        data_key = self._kms_decrypt(payload.kms_key_id, payload.wrapped_key)
        pt = AESGCM(data_key).decrypt(payload.iv, payload.ciphertext, aad)
        return pt.decode()
