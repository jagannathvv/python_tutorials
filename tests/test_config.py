"""Config overlays + secret resolution."""
from __future__ import annotations

import os
from pathlib import Path

import yaml

from accelerators.core.config import load_config


def _write(p: Path, data: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump(data))


def test_env_overlay_merges(tmp_path, monkeypatch):
    base = tmp_path / "p.yaml"
    over = tmp_path / "p.yaml.d" / "prod.yaml"
    _write(base, {"platform": "databricks", "cluster": {"workers": 4}})
    _write(over, {"cluster": {"workers": 16}, "extra": "value"})
    cfg = load_config(base, env="prod")
    assert cfg.get("cluster.workers") == 16
    assert cfg.get("platform") == "databricks"
    assert cfg.get("extra") == "value"


def test_env_var_secret_substitution(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRET", "shhh")
    base = tmp_path / "p.yaml"
    _write(base, {"token": "${env:SECRET}"})
    cfg = load_config(base)
    assert cfg.get("token") == "shhh"


def test_require_raises_on_missing(tmp_path):
    base = tmp_path / "p.yaml"
    _write(base, {})
    cfg = load_config(base)
    try:
        cfg.require("missing")
    except KeyError:
        return
    raise AssertionError("Expected KeyError")
