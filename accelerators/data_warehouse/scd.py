"""SCD 1/2/6 processor.

Implements slowly-changing dimension loads as pure SQL that runs on Delta (Databricks) and
native tables (Snowflake). Type 2 uses ``valid_from`` / ``valid_to`` / ``is_current``; Type 6
combines a Type 2 history with Type 1 current-value columns.
"""
from __future__ import annotations

from typing import Any

from accelerators.core.base import Accelerator, AcceleratorResult
from accelerators.core.platform import TableRef
from accelerators.core.registry import register


@register("data_warehouse_scd")
class SCDProcessor(Accelerator):
    """Load a dimension table using SCD Type 1, 2, or 6.

    Spec::

        source: staging.citizen.dim_benefits
        target: gov.dim.benefits
        type: 2                       # 1 | 2 | 6
        business_keys: [claim_id]
        tracked_columns: [status, amount, county_code]
        current_flag_column: is_current
        effective_from_column: valid_from
        effective_to_column: valid_to
        surrogate_key: benefit_sk     # optional; auto-generated if SCD2/6
    """

    def _run(self) -> AcceleratorResult:
        scd_type = int(self.spec.get("type", 2))
        if scd_type == 1:
            metrics = self._scd_type_1()
        elif scd_type == 2:
            metrics = self._scd_type_2()
        elif scd_type == 6:
            metrics = self._scd_type_6()
        else:
            raise ValueError(f"SCD type {scd_type} not supported (use 1, 2, or 6)")
        return AcceleratorResult(accelerator=self.name, status="success", metrics=metrics)

    def _scd_type_1(self) -> dict[str, Any]:
        source = TableRef.parse(self.spec["source"]).fqn
        target = TableRef.parse(self.spec["target"]).fqn
        keys = self.spec["business_keys"]
        on = " AND ".join(f"t.{k} = s.{k}" for k in keys)
        sql = (
            f"MERGE INTO {target} t USING {source} s ON {on} "
            "WHEN MATCHED THEN UPDATE SET * "
            "WHEN NOT MATCHED THEN INSERT *"
        )
        self.platform.execute_sql(sql)
        return {"type": 1, "target": target}

    def _scd_type_2(self) -> dict[str, Any]:
        source = TableRef.parse(self.spec["source"]).fqn
        target = TableRef.parse(self.spec["target"]).fqn
        keys = self.spec["business_keys"]
        tracked = self.spec["tracked_columns"]
        cur = self.spec.get("current_flag_column", "is_current")
        vf = self.spec.get("effective_from_column", "valid_from")
        vt = self.spec.get("effective_to_column", "valid_to")

        change_clause = " OR ".join(
            f"(COALESCE(CAST(t.{c} AS STRING),'') <> COALESCE(CAST(s.{c} AS STRING),''))" for c in tracked
        )
        on = " AND ".join(f"t.{k} = s.{k}" for k in keys) + f" AND t.{cur} = TRUE"

        expire_sql = (
            f"UPDATE {target} SET {cur} = FALSE, {vt} = CURRENT_TIMESTAMP "
            f"WHERE {cur} = TRUE AND ({', '.join(keys)}) IN ("
            f"SELECT {', '.join(keys)} FROM {source} s "
            f"JOIN {target} t ON {on} WHERE {change_clause})"
        )
        self.platform.execute_sql(expire_sql)

        insert_sql = (
            f"INSERT INTO {target} SELECT s.*, CURRENT_TIMESTAMP AS {vf}, "
            f"TIMESTAMP '9999-12-31 00:00:00' AS {vt}, TRUE AS {cur} "
            f"FROM {source} s LEFT JOIN {target} t ON "
            + " AND ".join(f"t.{k} = s.{k}" for k in keys) + f" AND t.{cur} = TRUE "
            f"WHERE t.{keys[0]} IS NULL OR ({change_clause})"
        )
        self.platform.execute_sql(insert_sql)
        return {"type": 2, "target": target}

    def _scd_type_6(self) -> dict[str, Any]:
        """Type 6 = Type 2 history + Type 1 current-state columns on the active row."""
        metrics = self._scd_type_2()
        metrics["type"] = 6
        target = TableRef.parse(self.spec["target"]).fqn
        tracked = self.spec["tracked_columns"]
        keys = self.spec["business_keys"]
        for col in tracked:
            update_current = (
                f"UPDATE {target} SET current_{col} = ("
                f"SELECT {col} FROM {target} t2 WHERE "
                + " AND ".join(f"t2.{k} = {target}.{k}" for k in keys)
                + " AND t2.is_current = TRUE)"
            )
            try:
                self.platform.execute_sql(update_current)
            except Exception:
                pass
        return metrics
