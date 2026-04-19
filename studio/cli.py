"""`govstudio` command-line interface.

Lightweight wrapper that wires the config loader, orchestrator and individual accelerators so
operators can script everything without writing Python. Designed to run identically in a
Databricks job, Snowflake task, GitHub Actions workflow, or a local laptop.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import typer
import yaml
from rich.console import Console
from rich.table import Table

from accelerators.core.config import load_config
from accelerators.core.logger import configure_logging, get_logger
from accelerators.core.platform import PlatformFactory
from accelerators.core.registry import AcceleratorRegistry
from studio.orchestrator import Orchestrator
from studio.pipeline_builder import Pipeline

app = typer.Typer(help="GovStudio - Data Engineering Studio for Government/Public Sector")
console = Console()
log = get_logger("studio.cli")


@app.callback()
def _root(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    configure_logging("DEBUG" if verbose else "INFO")


@app.command()
def list_accelerators() -> None:
    """List all registered accelerators."""
    table = Table("Name", "Description")
    descriptions = {
        "data_profiling": "Column + table statistical profile",
        "data_quality": "Declarative DQ rule engine with quarantine",
        "data_ingestion": "Source -> bronze ingestion with CDC",
        "data_validation": "Schema contract + referential checks",
        "data_governance": "Catalog sync + tags + grants",
        "data_observability": "Freshness/volume/drift SLOs + alerts",
        "data_warehouse_scd": "SCD 1/2/6 dimension loader",
        "data_warehouse_dim": "Conformed dimension builder",
        "data_warehouse_fact": "Star-schema fact builder",
        "data_security_pii": "PII/PHI/CUI classification",
        "data_security_mask": "Column masking policy engine",
        "data_security_rbac": "Role-based access reconciliation",
    }
    for name in AcceleratorRegistry.available():
        table.add_row(name, descriptions.get(name, ""))
    console.print(table)


@app.command()
def run(
    manifest: Path = typer.Option(..., "--manifest", "-m", help="Path to pipeline YAML"),
    platform: str | None = typer.Option(None, "--platform", "-p", help="Override platform"),
    env: str | None = typer.Option(None, "--env", "-e", help="Environment overlay (dev/stg/prod)"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Validate manifest without executing"),
    output: Path | None = typer.Option(None, "--output", "-o", help="Write run report JSON here"),
) -> None:
    """Run a pipeline manifest."""
    cfg = load_config(manifest, env=env)
    data = cfg.as_dict()
    if platform:
        data["platform"] = platform
    pipeline = Pipeline.from_dict(data)

    if dry_run:
        order = [s.name for s in pipeline.topological_order()]
        console.print(f"[green]DAG OK[/green] - {len(order)} steps, order: {order}")
        raise typer.Exit(0)

    run_report = Orchestrator(pipeline).run()
    report_dict = run_report.as_dict()
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report_dict, indent=2))
    _print_run_summary(report_dict)
    sys.exit(0 if run_report.status != "failure" else 1)


@app.command()
def profile(
    table: str = typer.Option(..., "--table", "-t"),
    platform: str = typer.Option("local", "--platform", "-p"),
    config: Path | None = typer.Option(None, "--platform-config"),
    output: Path | None = typer.Option(None, "--output", "-o"),
) -> None:
    """One-shot profile for an ad-hoc table."""
    p_cfg = yaml.safe_load(config.read_text()) if config else {}
    pf = PlatformFactory.create(platform, p_cfg)
    profiler_cls = AcceleratorRegistry.get("data_profiling")
    result = profiler_cls(pf, {"table": table, "output_path": str(output) if output else None}).run()
    console.print_json(data=result.as_dict())


@app.command()
def quality(
    rules: Path = typer.Option(..., "--rules", "-r", help="Path to DQ rules YAML"),
    platform: str = typer.Option("local", "--platform", "-p"),
    platform_config: Path | None = typer.Option(None, "--platform-config"),
) -> None:
    """Run DQ rules on a table."""
    spec = yaml.safe_load(rules.read_text())
    p_cfg = yaml.safe_load(platform_config.read_text()) if platform_config else {}
    pf = PlatformFactory.create(platform, p_cfg)
    engine_cls = AcceleratorRegistry.get("data_quality")
    result = engine_cls(pf, spec).run()
    console.print_json(data=result.as_dict())
    if not result.ok():
        raise typer.Exit(1)


@app.command()
def scan_pii(
    table: str = typer.Option(..., "--table", "-t"),
    platform: str = typer.Option("databricks", "--platform", "-p"),
    platform_config: Path | None = typer.Option(None, "--platform-config"),
    write_tags: bool = typer.Option(False, "--write-tags"),
) -> None:
    """Scan a table for PII and optionally tag it."""
    p_cfg = yaml.safe_load(platform_config.read_text()) if platform_config else {}
    pf = PlatformFactory.create(platform, p_cfg)
    impl = AcceleratorRegistry.get("data_security_pii")
    result = impl(pf, {"table": table, "write_tags": write_tags}).run()
    console.print_json(data=result.as_dict())


def _print_run_summary(report: dict) -> None:
    table = Table("Step", "Accelerator", "Status", "Duration(ms)")
    for s in report["steps"]:
        d = (s.get("result") or {}).get("duration_ms", 0)
        colored = {"success": "[green]success", "warning": "[yellow]warning", "failure": "[red]failure"}.get(s["status"], s["status"])
        table.add_row(s["step"], s["accelerator"], colored, str(d))
    console.print(table)
    console.print(f"[bold]Pipeline status:[/bold] {report['status'].upper()}    run_id={report['run_id']}")


if __name__ == "__main__":
    app()
