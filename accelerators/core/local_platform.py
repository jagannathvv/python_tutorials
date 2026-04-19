"""Local pandas-backed platform for unit tests & demo environments.

Not for production. Enables running the entire studio on a laptop without Databricks/Snowflake
credentials so accelerators stay end-to-end testable in CI.
"""
from __future__ import annotations

from typing import Any, Iterable

from accelerators.core.platform import Platform, PlatformFactory, TableRef


class LocalPlatform(Platform):
    name = "local"

    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config
        self._tables: dict[str, Any] = {}
        self._tags: dict[str, dict[str, str]] = {}

    def execute_sql(self, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        return []

    def read_table(self, ref: TableRef, columns: list[str] | None = None, limit: int | None = None) -> Any:
        df = self._tables.get(ref.fqn)
        if df is None:
            raise KeyError(f"Local table not found: {ref.fqn}")
        if columns:
            df = df[columns]
        if limit:
            df = df.head(limit)
        return df.copy()

    def write_table(self, df: Any, ref: TableRef, mode: str = "append", partition_by=None, merge_keys=None) -> None:
        import pandas as pd
        if merge_keys and ref.fqn in self._tables:
            existing = self._tables[ref.fqn]
            merged = pd.concat([existing, df]).drop_duplicates(subset=merge_keys, keep="last")
            self._tables[ref.fqn] = merged.reset_index(drop=True)
            return
        if mode == "overwrite" or ref.fqn not in self._tables:
            self._tables[ref.fqn] = df.copy()
        else:
            self._tables[ref.fqn] = pd.concat([self._tables[ref.fqn], df]).reset_index(drop=True)

    def table_exists(self, ref: TableRef) -> bool:
        return ref.fqn in self._tables

    def describe(self, ref: TableRef) -> list[dict[str, Any]]:
        df = self._tables[ref.fqn]
        return [{"name": c, "type": str(df[c].dtype), "nullable": True, "comment": None} for c in df.columns]

    def row_count(self, ref: TableRef) -> int:
        return len(self._tables[ref.fqn])

    def apply_tags(self, ref: TableRef, tags: dict[str, str], columns=None) -> None:
        self._tags.setdefault(ref.fqn, {}).update(tags)

    def apply_row_filter(self, ref: TableRef, policy_name: str, predicate: str) -> None:
        return

    def apply_column_mask(self, ref: TableRef, column: str, policy_name: str, expression: str) -> None:
        return

    def grant(self, principal: str, privileges: Iterable[str], ref: TableRef) -> None:
        return


PlatformFactory.register("local", LocalPlatform)
