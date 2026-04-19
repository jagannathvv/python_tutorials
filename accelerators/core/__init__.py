"""Core cross-cutting concerns: config, logging, platform abstraction, registry."""
from accelerators.core.base import Accelerator, AcceleratorResult
from accelerators.core.config import Config, load_config
from accelerators.core.logger import get_logger
from accelerators.core.platform import Platform, PlatformFactory
from accelerators.core.registry import AcceleratorRegistry, register

__all__ = [
    "Accelerator",
    "AcceleratorRegistry",
    "AcceleratorResult",
    "Config",
    "Platform",
    "PlatformFactory",
    "get_logger",
    "load_config",
    "register",
]
