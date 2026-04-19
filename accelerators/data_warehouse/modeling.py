"""Dimensional modeling helpers for Kimball-style star schemas."""
from __future__ import annotations

from typing import Any

from accelerators.core.base import Accelerator, AcceleratorResult
from accelerators.core.platform import TableRef
from accelerators.core.registry import register


@register("data_warehouse_dim")
class DimensionBuilder(Accelerator):
    """Create/refresh a conformed dimension with a surrogate key + lookup view.

    Spec::

        target: gov.dim.citizen
        source: staging.citizen.master
        natural_keys: [ssn_hash]
        attributes: [first_name, last_name, county_code, dob]
        surrogate_key: citizen_sk
    """

    def _run(self) -> AcceleratorResult:
        target = TableRef.parse(self.spec["target"]).fqn
        source = TableRef.parse(self.spec["source"]).fqn
        sk = self.spec.get("surrogate_key", "dim_sk")
        natural = self.spec["natural_keys"]
        attrs = self.spec["attributes"]
        cols = ", ".join([*natural, *attrs])
        nk_cond = " AND ".join(f"t.{k} = s.{k}" for k in natural)

        # Create a keyspace table if it doesn't exist. Simplified for portability.
        self.platform.execute_sql(
            f"CREATE TABLE IF NOT EXISTS {target} ({sk} BIGINT, {', '.join(f'{c} STRING' for c in natural + attrs)})"
        )
        merge = (
            f"MERGE INTO {target} t USING (SELECT DISTINCT {cols} FROM {source}) s "
            f"ON {nk_cond} WHEN NOT MATCHED THEN INSERT ({sk}, {cols}) "
            f"VALUES ((SELECT COALESCE(MAX({sk}),0) FROM {target}) + 1, "
            + ", ".join(f"s.{c}" for c in natural + attrs) + ")"
        )
        self.platform.execute_sql(merge)
        return AcceleratorResult(self.name, "success", metrics={"target": target})


@register("data_warehouse_fact")
class FactBuilder(Accelerator):
    """Load an append-only fact with FK lookups to each conformed dimension."""

    def _run(self) -> AcceleratorResult:
        target = TableRef.parse(self.spec["target"]).fqn
        source = TableRef.parse(self.spec["source"]).fqn
        measures = self.spec["measures"]
        dim_lookups = self.spec["dimension_lookups"]  # list of {dim_table, natural_keys, surrogate_key}

        select_cols: list[str] = []
        joins: list[str] = []
        for i, d in enumerate(dim_lookups):
            alias = f"d{i}"
            on = " AND ".join(f"{alias}.{k} = s.{k}" for k in d["natural_keys"])
            joins.append(f"LEFT JOIN {d['dim_table']} {alias} ON {on}")
            select_cols.append(f"{alias}.{d['surrogate_key']}")
        select_cols.extend([f"s.{m}" for m in measures])

        sql = f"INSERT INTO {target} SELECT {', '.join(select_cols)} FROM {source} s {' '.join(joins)}"
        self.platform.execute_sql(sql)
        return AcceleratorResult(self.name, "success", metrics={"target": target})
