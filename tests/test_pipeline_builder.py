"""Topological ordering + cycle detection."""
from __future__ import annotations

import pytest

from studio.pipeline_builder import Pipeline


def _p(steps):
    return Pipeline.from_dict({"name": "t", "steps": steps})


def test_linear_dependency_order():
    p = _p([
        {"name": "b", "accelerator": "x", "depends_on": ["a"]},
        {"name": "a", "accelerator": "x"},
        {"name": "c", "accelerator": "x", "depends_on": ["b"]},
    ])
    assert [s.name for s in p.topological_order()] == ["a", "b", "c"]


def test_cycle_detected():
    p = _p([
        {"name": "a", "accelerator": "x", "depends_on": ["b"]},
        {"name": "b", "accelerator": "x", "depends_on": ["a"]},
    ])
    with pytest.raises(ValueError):
        p.topological_order()


def test_unknown_dep_detected():
    p = _p([{"name": "a", "accelerator": "x", "depends_on": ["ghost"]}])
    with pytest.raises(KeyError):
        p.topological_order()
