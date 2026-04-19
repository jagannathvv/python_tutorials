"""Deterministic tokenizer invariants."""
from __future__ import annotations

import pytest

from accelerators.data_security.masking import DeterministicTokenizer


def test_tokenization_is_deterministic():
    tok = DeterministicTokenizer(b"0123456789abcdef0123456789abcdef")
    a = tok.tokenize("123-45-6789")
    b = tok.tokenize("123-45-6789")
    assert a == b


def test_tokenization_differs_per_input():
    tok = DeterministicTokenizer(b"0123456789abcdef0123456789abcdef")
    assert tok.tokenize("alice") != tok.tokenize("bob")


def test_short_key_rejected():
    with pytest.raises(ValueError):
        DeterministicTokenizer(b"too-short")


def test_tokenize_digits_preserves_length():
    tok = DeterministicTokenizer(b"0123456789abcdef0123456789abcdef")
    out = tok.tokenize_digits("123456789")
    assert len(out) == 9 and out.isdigit()
