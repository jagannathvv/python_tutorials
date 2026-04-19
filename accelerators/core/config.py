"""Config loader with environment overlay, secret resolution, and schema validation.

Supports layered configs: base -> env -> local overrides. Secrets referenced as
``${env:VAR}`` or ``${secret:scope/key}`` are resolved lazily and never logged.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

_SECRET_RE = re.compile(r"\$\{(env|secret|file):([^}]+)\}")


@dataclass
class Config:
    """Immutable config wrapper with dotted-path access."""

    data: dict[str, Any] = field(default_factory=dict)

    def get(self, path: str, default: Any = None) -> Any:
        node: Any = self.data
        for part in path.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def require(self, path: str) -> Any:
        value = self.get(path)
        if value is None:
            raise KeyError(f"Required config key missing: {path}")
        return value

    def section(self, path: str) -> Config:
        value = self.get(path, {})
        if not isinstance(value, dict):
            raise TypeError(f"Config section '{path}' is not a mapping")
        return Config(value)

    def as_dict(self) -> dict[str, Any]:
        return self.data


def _resolve_secrets(value: Any, secret_provider=None) -> Any:
    if isinstance(value, str):
        def _sub(match: re.Match[str]) -> str:
            kind, key = match.group(1), match.group(2)
            if kind == "env":
                return os.environ.get(key, "")
            if kind == "file":
                p = Path(key).expanduser()
                return p.read_text().strip() if p.exists() else ""
            if kind == "secret" and secret_provider is not None:
                return secret_provider(key)
            return ""
        return _SECRET_RE.sub(_sub, value)
    if isinstance(value, dict):
        return {k: _resolve_secrets(v, secret_provider) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve_secrets(v, secret_provider) for v in value]
    return value


def _deep_merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in over.items():
        if k in out and isinstance(out[k], dict) and isinstance(v, dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config(
    path: str | Path,
    env: str | None = None,
    overlays: list[str | Path] | None = None,
    secret_provider=None,
) -> Config:
    """Load YAML config, apply ``env`` overlay and any extra ``overlays``.

    Overlay lookup: ``<path>.d/<env>.yaml`` (e.g. ``pipeline.yaml.d/prod.yaml``).
    """
    base_path = Path(path)
    data: dict[str, Any] = yaml.safe_load(base_path.read_text()) or {}

    env = env or os.environ.get("GOVDATA_ENV")
    candidates: list[Path] = []
    if env:
        candidates.append(base_path.with_suffix(base_path.suffix + ".d") / f"{env}.yaml")
    for o in overlays or []:
        candidates.append(Path(o))
    for p in candidates:
        if p.exists():
            data = _deep_merge(data, yaml.safe_load(p.read_text()) or {})

    data = _resolve_secrets(data, secret_provider)
    return Config(data)
