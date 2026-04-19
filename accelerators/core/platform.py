"""Platform Abstraction Layer (PAL).

Every accelerator targets the abstract :class:`Platform` so the same pipeline runs unchanged on
Databricks, Snowflake, or a local engine. This is the backbone of the Lego-block design: swap
the platform, keep the accelerators.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Iterable


@dataclass(frozen=True)
class TableRef:
    """Fully qualified table reference."""
    catalog: str | None
    schema: str
    name: str

    @property
    def fqn(self) -> str:
        return ".".join(p for p in (self.catalog, self.schema, self.name) if p)

    @classmethod
    def parse(cls, fqn: str) -> TableRef:
        parts = fqn.split(".")
        if len(parts) == 3:
            return cls(parts[0], parts[1], parts[2])
        if len(parts) == 2:
            return cls(None, parts[0], parts[1])
        raise ValueError(f"Invalid table FQN: {fqn}")


class Platform(ABC):
    """Abstract compute + storage platform."""

    name: str

    @abstractmethod
    def execute_sql(self, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """Run a statement; return rows for SELECTs, ``[]`` for DDL/DML."""

    @abstractmethod
    def read_table(self, ref: TableRef, columns: list[str] | None = None, limit: int | None = None) -> Any:
        """Return a DataFrame (engine-native: Spark / Snowpark / pandas)."""

    @abstractmethod
    def write_table(
        self,
        df: Any,
        ref: TableRef,
        mode: str = "append",
        partition_by: list[str] | None = None,
        merge_keys: list[str] | None = None,
    ) -> None:
        """Persist a DataFrame with optional partitioning or MERGE semantics."""

    @abstractmethod
    def table_exists(self, ref: TableRef) -> bool: ...

    @abstractmethod
    def describe(self, ref: TableRef) -> list[dict[str, Any]]:
        """Return column metadata: name, type, nullable, comment."""

    @abstractmethod
    def row_count(self, ref: TableRef) -> int: ...

    @abstractmethod
    def apply_tags(self, ref: TableRef, tags: dict[str, str], columns: dict[str, dict[str, str]] | None = None) -> None:
        """Apply governance tags (Unity Catalog tags / Snowflake object tags)."""

    @abstractmethod
    def apply_row_filter(self, ref: TableRef, policy_name: str, predicate: str) -> None: ...

    @abstractmethod
    def apply_column_mask(self, ref: TableRef, column: str, policy_name: str, expression: str) -> None: ...

    @abstractmethod
    def grant(self, principal: str, privileges: Iterable[str], ref: TableRef) -> None: ...

    def close(self) -> None:  # pragma: no cover - optional
        return


class PlatformFactory:
    """Registry-driven factory so ``--platform databricks`` just works."""

    _providers: dict[str, type[Platform]] = {}

    @classmethod
    def register(cls, name: str, impl: type[Platform]) -> None:
        cls._providers[name.lower()] = impl

    @classmethod
    def create(cls, name: str, config: dict[str, Any]) -> Platform:
        key = name.lower()
        if key not in cls._providers:
            # Lazy-import known providers to avoid hard deps.
            if key == "databricks":
                from accelerators.core.databricks_platform import DatabricksPlatform
                cls._providers[key] = DatabricksPlatform
            elif key == "snowflake":
                from accelerators.core.snowflake_platform import SnowflakePlatform
                cls._providers[key] = SnowflakePlatform
            elif key == "local":
                from accelerators.core.local_platform import LocalPlatform
                cls._providers[key] = LocalPlatform
            else:
                raise ValueError(f"Unknown platform '{name}'. Registered: {list(cls._providers)}")
        return cls._providers[key](config)
