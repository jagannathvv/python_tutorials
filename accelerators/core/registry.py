"""Accelerator registry - the snap points for the Lego blocks.

Each framework decorates its entry class with ``@register("name")``. The studio looks up
accelerators by name from pipeline manifests, so new frameworks can be added without editing
the orchestrator.
"""
from __future__ import annotations

from typing import Callable

from accelerators.core.base import Accelerator


class AcceleratorRegistry:
    _registry: dict[str, type[Accelerator]] = {}

    @classmethod
    def register(cls, name: str, impl: type[Accelerator]) -> None:
        if name in cls._registry:
            raise ValueError(f"Accelerator '{name}' is already registered")
        cls._registry[name] = impl

    @classmethod
    def get(cls, name: str) -> type[Accelerator]:
        if name not in cls._registry:
            cls._bootstrap()
        if name not in cls._registry:
            raise KeyError(f"Unknown accelerator '{name}'. Registered: {sorted(cls._registry)}")
        return cls._registry[name]

    @classmethod
    def available(cls) -> list[str]:
        cls._bootstrap()
        return sorted(cls._registry)

    @classmethod
    def _bootstrap(cls) -> None:
        """Import every accelerator module so decorators run."""
        import importlib
        for mod in [
            "accelerators.data_profiling.profiler",
            "accelerators.data_quality.engine",
            "accelerators.data_ingestion.ingestor",
            "accelerators.data_validation.validator",
            "accelerators.data_governance.catalog",
            "accelerators.data_observability.observer",
            "accelerators.data_warehouse.scd",
            "accelerators.data_security.pii_detector",
            "accelerators.data_security.masking",
        ]:
            try:
                importlib.import_module(mod)
            except Exception:
                # Optional deps may not be installed; skip silently.
                pass


def register(name: str) -> Callable[[type[Accelerator]], type[Accelerator]]:
    def _wrap(cls: type[Accelerator]) -> type[Accelerator]:
        cls.name = name
        AcceleratorRegistry.register(name, cls)
        return cls
    return _wrap
