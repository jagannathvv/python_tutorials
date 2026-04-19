"""Databricks implementation of the Platform contract.

Uses Spark + Unity Catalog. SQL operations go via the active SparkSession when the accelerator
runs inside a job/notebook, and fall back to the SQL Warehouse REST client (``databricks-sdk``)
for external orchestration.
"""
from __future__ import annotations

from typing import Any, Iterable

from accelerators.core.logger import get_logger
from accelerators.core.platform import Platform, PlatformFactory, TableRef

log = get_logger(__name__)


class DatabricksPlatform(Platform):
    name = "databricks"

    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config
        self.catalog = config.get("catalog", "main")
        self.default_schema = config.get("schema", "default")
        self._spark = None
        self._sql_client = None

    @property
    def spark(self):
        if self._spark is None:
            try:
                from pyspark.sql import SparkSession
                self._spark = SparkSession.builder.getOrCreate()
            except Exception as exc:
                raise RuntimeError("Spark session unavailable; run on Databricks or install pyspark") from exc
        return self._spark

    @property
    def sql_client(self):
        if self._sql_client is None:
            from databricks.sdk import WorkspaceClient
            self._sql_client = WorkspaceClient(
                host=self.config.get("host"),
                token=self.config.get("token"),
            )
        return self._sql_client

    def execute_sql(self, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        log.info("sql.execute", platform=self.name, sql_preview=sql[:200])
        df = self.spark.sql(sql, args=params) if params else self.spark.sql(sql)
        if df.schema.fields:
            return [row.asDict(recursive=True) for row in df.collect()]
        return []

    def read_table(self, ref: TableRef, columns: list[str] | None = None, limit: int | None = None) -> Any:
        df = self.spark.table(ref.fqn)
        if columns:
            df = df.select(*columns)
        if limit:
            df = df.limit(limit)
        return df

    def write_table(
        self,
        df: Any,
        ref: TableRef,
        mode: str = "append",
        partition_by: list[str] | None = None,
        merge_keys: list[str] | None = None,
    ) -> None:
        if merge_keys:
            from delta.tables import DeltaTable
            target = DeltaTable.forName(self.spark, ref.fqn)
            cond = " AND ".join(f"t.{k} = s.{k}" for k in merge_keys)
            (
                target.alias("t")
                .merge(df.alias("s"), cond)
                .whenMatchedUpdateAll()
                .whenNotMatchedInsertAll()
                .execute()
            )
            return
        writer = df.write.format("delta").mode(mode).option("mergeSchema", "true")
        if partition_by:
            writer = writer.partitionBy(*partition_by)
        writer.saveAsTable(ref.fqn)

    def table_exists(self, ref: TableRef) -> bool:
        return self.spark.catalog.tableExists(ref.fqn)

    def describe(self, ref: TableRef) -> list[dict[str, Any]]:
        rows = self.spark.sql(f"DESCRIBE TABLE {ref.fqn}").collect()
        out: list[dict[str, Any]] = []
        for r in rows:
            if not r["col_name"] or r["col_name"].startswith("#"):
                continue
            out.append({
                "name": r["col_name"],
                "type": r["data_type"],
                "comment": r["comment"],
                "nullable": True,
            })
        return out

    def row_count(self, ref: TableRef) -> int:
        return self.spark.table(ref.fqn).count()

    def apply_tags(self, ref: TableRef, tags: dict[str, str], columns: dict[str, dict[str, str]] | None = None) -> None:
        for k, v in tags.items():
            self.execute_sql(f"ALTER TABLE {ref.fqn} SET TAGS ('{k}' = '{v}')")
        for col, col_tags in (columns or {}).items():
            for k, v in col_tags.items():
                self.execute_sql(f"ALTER TABLE {ref.fqn} ALTER COLUMN {col} SET TAGS ('{k}' = '{v}')")

    def apply_row_filter(self, ref: TableRef, policy_name: str, predicate: str) -> None:
        self.execute_sql(
            f"CREATE OR REPLACE FUNCTION {policy_name}(user STRING) RETURNS BOOLEAN "
            f"RETURN {predicate}"
        )
        self.execute_sql(f"ALTER TABLE {ref.fqn} SET ROW FILTER {policy_name} ON (current_user())")

    def apply_column_mask(self, ref: TableRef, column: str, policy_name: str, expression: str) -> None:
        self.execute_sql(
            f"CREATE OR REPLACE FUNCTION {policy_name}(val STRING) RETURNS STRING "
            f"RETURN {expression}"
        )
        self.execute_sql(f"ALTER TABLE {ref.fqn} ALTER COLUMN {column} SET MASK {policy_name}")

    def grant(self, principal: str, privileges: Iterable[str], ref: TableRef) -> None:
        privs = ", ".join(privileges)
        self.execute_sql(f"GRANT {privs} ON TABLE {ref.fqn} TO `{principal}`")


PlatformFactory.register("databricks", DatabricksPlatform)
