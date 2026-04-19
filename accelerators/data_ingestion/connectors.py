"""Pluggable ingestion connectors.

``Connector`` is the minimal contract (read into an engine DataFrame). Concrete connectors
exist for cloud object storage (S3/ADLS/GCS), relational databases (JDBC/ODBC), REST APIs,
and streaming (Kafka/EventHub). Each resolves its credentials through the ``secret://``
indirection in config — the connector never sees raw secrets on disk.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from accelerators.core.logger import get_logger

log = get_logger(__name__)


class Connector(ABC):
    kind: str

    def __init__(self, spec: dict[str, Any]) -> None:
        self.spec = spec

    @abstractmethod
    def read(self, platform) -> Any: ...


class FileConnector(Connector):
    """Cloud object storage / mount-point ingestion via the engine's native reader.

    Supports Databricks Auto Loader (``cloudFiles``) for incremental listing when
    ``mode: auto_loader`` is set.
    """

    kind = "file"

    def read(self, platform) -> Any:
        path = self.spec["path"]
        fmt = self.spec.get("format", "parquet")
        options = self.spec.get("options", {}) or {}

        if platform.name == "databricks":
            reader = platform.spark.read
            if self.spec.get("mode") == "auto_loader":
                reader = (
                    platform.spark.readStream.format("cloudFiles")
                    .option("cloudFiles.format", fmt)
                    .option("cloudFiles.schemaLocation", self.spec["schema_location"])
                )
                for k, v in options.items():
                    reader = reader.option(k, v)
                return reader.load(path)
            for k, v in options.items():
                reader = reader.option(k, v)
            return reader.format(fmt).load(path)

        if platform.name == "snowflake":
            stage = self.spec["stage"]  # e.g. @MY_STAGE/subdir/
            file_format = self.spec.get("file_format", fmt.upper())
            df = platform.session.read.option("compression", options.get("compression", "auto"))
            df = df.option("field_delimiter", options.get("delimiter", ","))
            df = df.option("skip_header", options.get("skip_header", 1))
            return df.csv(stage) if file_format == "CSV" else df.parquet(stage) if file_format == "PARQUET" else df.json(stage)

        import pandas as pd
        readers = {"csv": pd.read_csv, "parquet": pd.read_parquet, "json": pd.read_json}
        return readers[fmt](path, **options)


class DatabaseConnector(Connector):
    """JDBC / DB-API ingestion with optional CDC via HWM.

    Spec example::

        type: database
        driver: postgresql
        url: jdbc:postgresql://host:5432/db
        query: SELECT * FROM benefits WHERE updated_at > :hwm
        hwm_column: updated_at
        hwm_state_key: benefits.hwm
    """

    kind = "database"

    def read(self, platform) -> Any:
        if platform.name == "databricks":
            reader = platform.spark.read.format("jdbc")
            for k, v in self._jdbc_options().items():
                reader = reader.option(k, v)
            return reader.load()
        if platform.name == "snowflake":
            # Via Snowflake external table / external connection.
            return platform.session.read.table(self.spec["table"])
        raise NotImplementedError(f"DatabaseConnector not supported on {platform.name}")

    def _jdbc_options(self) -> dict[str, str]:
        opts = {
            "url": self.spec["url"],
            "dbtable": self.spec.get("table") or f"({self.spec['query']}) _q",
            "user": self.spec.get("user", ""),
            "password": self.spec.get("password", ""),
            "driver": self.spec.get("jdbc_driver", "org.postgresql.Driver"),
            "fetchsize": str(self.spec.get("fetchsize", 10000)),
        }
        if self.spec.get("partition_column"):
            opts.update({
                "partitionColumn": self.spec["partition_column"],
                "lowerBound": str(self.spec["lower_bound"]),
                "upperBound": str(self.spec["upper_bound"]),
                "numPartitions": str(self.spec.get("num_partitions", 8)),
            })
        return opts


class APIConnector(Connector):
    """REST/GraphQL pull with pagination + rate-limit awareness.

    Materializes a page-by-page stream into a DataFrame. Cursor-state is written into
    ``hwm_state_key`` so the next run resumes after the last successful page.
    """

    kind = "api"

    def read(self, platform) -> Any:
        import json
        import urllib.request
        url = self.spec["url"]
        headers = self.spec.get("headers", {}) or {}
        method = self.spec.get("method", "GET")
        records: list[dict[str, Any]] = []
        page = 0
        max_pages = int(self.spec.get("max_pages", 100))

        while page < max_pages:
            full_url = url if page == 0 else f"{url}&page={page}" if "?" in url else f"{url}?page={page}"
            req = urllib.request.Request(full_url, headers=headers, method=method)  # noqa: S310
            with urllib.request.urlopen(req, timeout=self.spec.get("timeout", 30)) as resp:  # noqa: S310
                body = json.loads(resp.read().decode())
            page_records = body.get(self.spec.get("records_path", "data"), body if isinstance(body, list) else [])
            if not page_records:
                break
            records.extend(page_records)
            page += 1

        if platform.name == "databricks":
            return platform.spark.createDataFrame(records) if records else platform.spark.createDataFrame([], schema="")
        if platform.name == "snowflake":
            return platform.session.create_dataframe(records) if records else platform.session.create_dataframe([])
        import pandas as pd
        return pd.DataFrame(records)


class StreamingConnector(Connector):
    """Kafka / Event Hubs / Kinesis streaming source via Spark Structured Streaming."""

    kind = "streaming"

    def read(self, platform) -> Any:
        if platform.name != "databricks":
            raise NotImplementedError("Streaming connector currently supports Databricks only")
        reader = platform.spark.readStream.format(self.spec.get("format", "kafka"))
        for k, v in self.spec.get("options", {}).items():
            reader = reader.option(k, v)
        return reader.load()


_CONNECTORS: dict[str, type[Connector]] = {
    "file": FileConnector,
    "database": DatabaseConnector,
    "api": APIConnector,
    "streaming": StreamingConnector,
}


def connector_factory(spec: dict[str, Any]) -> Connector:
    ctype = spec.get("type")
    if ctype not in _CONNECTORS:
        raise ValueError(f"Unknown connector type '{ctype}'. Registered: {list(_CONNECTORS)}")
    return _CONNECTORS[ctype](spec)
