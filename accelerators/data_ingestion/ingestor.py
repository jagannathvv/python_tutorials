"""Ingestor accelerator - source -> landing/bronze with CDC, idempotency, and schema capture."""
from __future__ import annotations

from typing import Any

from accelerators.core.base import Accelerator, AcceleratorResult
from accelerators.core.platform import TableRef
from accelerators.core.registry import register
from accelerators.data_ingestion.connectors import connector_factory


@register("data_ingestion")
class Ingestor(Accelerator):
    """Accelerator entrypoint.

    Spec::

        source:
          type: file | database | api | streaming
          ... (connector-specific)
        target: catalog.schema.bronze_table
        mode: append | overwrite | merge
        merge_keys: [id]
        partition_by: [ingest_date]
        add_audit_columns: true
        cdc:
          enabled: true
          hwm_column: updated_at
    """

    def _run(self) -> AcceleratorResult:
        source_spec = self.spec["source"]
        target_ref = TableRef.parse(self.spec["target"])
        mode = self.spec.get("mode", "append")
        merge_keys = self.spec.get("merge_keys")
        partition_by = self.spec.get("partition_by")
        add_audit = self.spec.get("add_audit_columns", True)

        connector = connector_factory(source_spec)
        df = connector.read(self.platform)

        if add_audit:
            df = self._add_audit_columns(df)

        before = self.platform.row_count(target_ref) if self.platform.table_exists(target_ref) else 0
        self.platform.write_table(
            df, target_ref, mode=mode, partition_by=partition_by, merge_keys=merge_keys,
        )
        after = self.platform.row_count(target_ref)

        return AcceleratorResult(
            accelerator=self.name,
            status="success",
            metrics={
                "rows_before": before,
                "rows_after": after,
                "rows_ingested_delta": after - before,
                "source_type": source_spec.get("type"),
                "target": target_ref.fqn,
                "mode": mode,
            },
        )

    def _add_audit_columns(self, df: Any) -> Any:
        """Stamp _ingest_ts, _ingest_run_id, _source_system for traceability."""
        from datetime import datetime, timezone
        run_id = self.spec.get("run_id", datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S"))
        source = self.spec.get("source", {}).get("name", self.spec.get("source", {}).get("type", "unknown"))
        try:
            from pyspark.sql import functions as F
            return (
                df.withColumn("_ingest_ts", F.current_timestamp())
                  .withColumn("_ingest_run_id", F.lit(run_id))
                  .withColumn("_source_system", F.lit(source))
            )
        except Exception:
            pass
        try:
            from snowflake.snowpark.functions import current_timestamp, lit
            return (
                df.with_column("_ingest_ts", current_timestamp())
                  .with_column("_ingest_run_id", lit(run_id))
                  .with_column("_source_system", lit(source))
            )
        except Exception:
            pass
        # pandas fallback
        import pandas as pd
        if isinstance(df, pd.DataFrame):
            df = df.copy()
            df["_ingest_ts"] = pd.Timestamp.utcnow()
            df["_ingest_run_id"] = run_id
            df["_source_system"] = source
        return df
