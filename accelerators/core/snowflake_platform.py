"""Snowflake implementation of the Platform contract.

Uses Snowpark for DataFrame ops and the Python connector for DDL/metadata. Honors
FedRAMP-aligned hardening (TLS only, key-pair auth, private link) when configured.
"""
from __future__ import annotations

from typing import Any, Iterable

from accelerators.core.logger import get_logger
from accelerators.core.platform import Platform, PlatformFactory, TableRef

log = get_logger(__name__)


class SnowflakePlatform(Platform):
    name = "snowflake"

    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config
        self.database = config.get("database")
        self.default_schema = config.get("schema", "PUBLIC")
        self._session = None
        self._conn = None

    @property
    def session(self):
        if self._session is None:
            from snowflake.snowpark import Session
            self._session = Session.builder.configs(self._connection_params()).create()
        return self._session

    @property
    def conn(self):
        if self._conn is None:
            import snowflake.connector
            self._conn = snowflake.connector.connect(**self._connection_params())
        return self._conn

    def _connection_params(self) -> dict[str, Any]:
        params = {
            "account": self.config["account"],
            "user": self.config["user"],
            "warehouse": self.config.get("warehouse"),
            "database": self.database,
            "schema": self.default_schema,
            "role": self.config.get("role"),
            "client_session_keep_alive": False,
            "ocsp_fail_open": False,
        }
        if "private_key_path" in self.config:
            params["private_key_file"] = self.config["private_key_path"]
        elif "password" in self.config:
            params["password"] = self.config["password"]
        return {k: v for k, v in params.items() if v is not None}

    def execute_sql(self, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        log.info("sql.execute", platform=self.name, sql_preview=sql[:200])
        cur = self.conn.cursor(dict_cursor=True) if hasattr(self.conn, "cursor") else None
        try:
            if cur is None:
                return []
            cur.execute(sql, params or {})
            if cur.description:
                return list(cur.fetchall())
            return []
        finally:
            if cur is not None:
                cur.close()

    def read_table(self, ref: TableRef, columns: list[str] | None = None, limit: int | None = None) -> Any:
        df = self.session.table(ref.fqn)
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
        partition_by: list[str] | None = None,  # Snowflake uses clustering, not partitions
        merge_keys: list[str] | None = None,
    ) -> None:
        if merge_keys:
            stage = f"{ref.fqn}__stage"
            df.write.mode("overwrite").save_as_table(stage, table_type="temporary")
            cond = " AND ".join(f"t.{k} = s.{k}" for k in merge_keys)
            self.execute_sql(
                f"MERGE INTO {ref.fqn} t USING {stage} s ON {cond} "
                "WHEN MATCHED THEN UPDATE SET * WHEN NOT MATCHED THEN INSERT *"
            )
            return
        df.write.mode(mode).save_as_table(ref.fqn)
        if partition_by:
            cols = ", ".join(partition_by)
            self.execute_sql(f"ALTER TABLE {ref.fqn} CLUSTER BY ({cols})")

    def table_exists(self, ref: TableRef) -> bool:
        rows = self.execute_sql(
            "SELECT COUNT(*) AS C FROM INFORMATION_SCHEMA.TABLES "
            f"WHERE TABLE_SCHEMA = '{ref.schema.upper()}' AND TABLE_NAME = '{ref.name.upper()}'"
        )
        return bool(rows and int(list(rows[0].values())[0]) > 0)

    def describe(self, ref: TableRef) -> list[dict[str, Any]]:
        rows = self.execute_sql(
            "SELECT COLUMN_NAME AS name, DATA_TYPE AS type, IS_NULLABLE AS nullable, COMMENT AS comment "
            "FROM INFORMATION_SCHEMA.COLUMNS "
            f"WHERE TABLE_SCHEMA = '{ref.schema.upper()}' AND TABLE_NAME = '{ref.name.upper()}' "
            "ORDER BY ORDINAL_POSITION"
        )
        return [
            {"name": r["NAME"], "type": r["TYPE"], "nullable": r["NULLABLE"] == "YES", "comment": r.get("COMMENT")}
            for r in rows
        ]

    def row_count(self, ref: TableRef) -> int:
        rows = self.execute_sql(f"SELECT COUNT(*) AS C FROM {ref.fqn}")
        return int(list(rows[0].values())[0]) if rows else 0

    def apply_tags(self, ref: TableRef, tags: dict[str, str], columns: dict[str, dict[str, str]] | None = None) -> None:
        for k, v in tags.items():
            self.execute_sql(f"ALTER TABLE {ref.fqn} SET TAG {k} = '{v}'")
        for col, col_tags in (columns or {}).items():
            for k, v in col_tags.items():
                self.execute_sql(f"ALTER TABLE {ref.fqn} MODIFY COLUMN {col} SET TAG {k} = '{v}'")

    def apply_row_filter(self, ref: TableRef, policy_name: str, predicate: str) -> None:
        self.execute_sql(
            f"CREATE ROW ACCESS POLICY IF NOT EXISTS {policy_name} AS (u STRING) "
            f"RETURNS BOOLEAN -> {predicate}"
        )
        self.execute_sql(
            f"ALTER TABLE {ref.fqn} ADD ROW ACCESS POLICY {policy_name} ON (CURRENT_USER())"
        )

    def apply_column_mask(self, ref: TableRef, column: str, policy_name: str, expression: str) -> None:
        self.execute_sql(
            f"CREATE MASKING POLICY IF NOT EXISTS {policy_name} AS (val STRING) "
            f"RETURNS STRING -> {expression}"
        )
        self.execute_sql(
            f"ALTER TABLE {ref.fqn} MODIFY COLUMN {column} SET MASKING POLICY {policy_name}"
        )

    def grant(self, principal: str, privileges: Iterable[str], ref: TableRef) -> None:
        privs = ", ".join(privileges)
        self.execute_sql(f"GRANT {privs} ON TABLE {ref.fqn} TO ROLE {principal}")

    def close(self) -> None:
        if self._session is not None:
            self._session.close()
        if self._conn is not None:
            self._conn.close()


PlatformFactory.register("snowflake", SnowflakePlatform)
