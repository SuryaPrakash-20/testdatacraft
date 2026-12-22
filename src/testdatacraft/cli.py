"""Command line interface:  tdc generate schema.yaml --profile pipeline_testing"""

from __future__ import annotations

from enum import Enum
from importlib.util import find_spec
from pathlib import Path
from typing import Annotated

import typer
import yaml

from . import __version__
from .drift import export_drift, parse_ops, run_drift
from .engine import GenerationError, check_feasibility
from .engine import generate as generate_data
from .exporters import ExporterUnavailableError, ExportOptions, export_dataset
from .graph import CycleError, generation_order
from .profiles import PROFILES, resolve_settings, scale_schema
from .quality import apply_quality
from .schema import load_schema

app = typer.Typer(
    help="TestDataCraft: purpose-driven test data for ETL / pipeline testing.",
    no_args_is_help=True,
    add_completion=False,
)

ERRORS = (
    GenerationError,
    CycleError,
    ExporterUnavailableError,
    ValueError,
    FileNotFoundError,
    yaml.YAMLError,
)


class Mode(str, Enum):
    clean = "clean"
    realistic = "realistic"
    mixed = "mixed"


class Fmt(str, Enum):
    csv = "csv"
    json = "json"
    jsonl = "jsonl"
    parquet = "parquet"


def _version(value: bool) -> None:
    if value:
        typer.echo(f"testdatacraft {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool, typer.Option("--version", callback=_version, is_eager=True, help="Show version.")
    ] = False,
) -> None:
    pass


def _fail(message: str) -> typer.Exit:
    typer.echo(f"error: {message}", err=True)
    return typer.Exit(code=1)


SchemaArg = Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="Schema YAML file.")]


@app.command()
def generate(
    schema: SchemaArg,
    profile: Annotated[
        str | None,
        typer.Option("--profile", "-p", help="Purpose: demo, functional, pipeline_testing, ..."),
    ] = None,
    mode: Annotated[
        Mode | None, typer.Option("--mode", "-m", help="Quality mode (overrides the profile).")
    ] = None,
    fmt: Annotated[
        Fmt | None, typer.Option("--format", "-f", help="Output file format.")
    ] = None,
    scale: Annotated[
        float | None, typer.Option("--scale", help="Multiply every table's row count.")
    ] = None,
    seed: Annotated[int, typer.Option("--seed", "-s", help="Same seed = same data.")] = 42,
    out: Annotated[Path, typer.Option("--out", "-o", help="Output folder.")] = Path("output"),
    delimiter: Annotated[str, typer.Option(help="CSV delimiter (one character).")] = ",",
    encoding: Annotated[str, typer.Option(help="File encoding: utf-8 or utf-8-sig.")] = "utf-8",
    null_as: Annotated[str, typer.Option(help="How nulls are written in CSV.")] = "",
    manifest: Annotated[
        bool | None, typer.Option("--manifest/--no-manifest", help="Write manifest.json.")
    ] = None,
) -> None:
    """Generate test data for every table in SCHEMA and write it to a folder."""
    try:
        settings = resolve_settings(
            profile,
            mode=mode.value if mode else None,
            fmt=fmt.value if fmt else None,
            manifest=manifest,
            scale=scale,
        )
        note = None
        if (
            settings.fmt == "parquet"
            and not settings.fmt_from_user
            and find_spec("pyarrow") is None
        ):
            settings.fmt = "csv"
            note = "pyarrow is not installed, so the profile's parquet format falls back to csv"

        spec = scale_schema(load_schema(schema), settings.scale)
        problems = check_feasibility(spec)
        if problems:
            raise GenerationError("; ".join(problems))
        clean = generate_data(spec, seed=seed)
        data, man = apply_quality(spec, clean, settings.mode, seed=seed)
        options = ExportOptions(delimiter=delimiter, encoding=encoding, null_repr=null_as)
        result = export_dataset(
            data, out, settings.fmt, options, man if settings.manifest else None
        )
    except ERRORS as exc:
        raise _fail(str(exc)) from exc

    head = f"schema: {spec.name}   mode: {settings.mode}   format: {settings.fmt}   seed: {seed}"
    if settings.profile:
        head += f"   profile: {settings.profile}"
    typer.echo(head)
    if settings.scale != 1:
        typer.echo(f"scale: x{settings.scale:g}")
    for name, table in data.items():
        typer.echo(f"  {name:<20} {table.n_rows:>8} rows")
    if man.events or man.duplicates:
        typer.echo(
            f"injected: {len(man.events)} cell changes, {len(man.duplicates)} duplicate rows"
        )
    if note:
        typer.echo(f"note: {note}")
    for warning in result.warnings:
        typer.echo(f"warning: {warning}")
    typer.echo(f"wrote {len(result.paths)} files to {out}")


@app.command()
def drift(
    schema: SchemaArg,
    batches: Annotated[int, typer.Option("--batches", "-b", min=1, help="Number of batches.")] = 4,
    ops_per_batch: Annotated[
        int, typer.Option("--ops-per-batch", min=0, help="Schema changes introduced per batch.")
    ] = 2,
    ops: Annotated[
        str, typer.Option("--ops", help="all, or a list of: add,drop,rename,type,reorder")
    ] = "all",
    fmt: Annotated[Fmt, typer.Option("--format", "-f", help="Output file format.")] = Fmt.csv,
    seed: Annotated[int, typer.Option("--seed", "-s", help="Same seed = same batches.")] = 42,
    out: Annotated[Path, typer.Option("--out", "-o", help="Output folder.")] = Path("output"),
    delimiter: Annotated[str, typer.Option(help="CSV delimiter (one character).")] = ",",
    encoding: Annotated[str, typer.Option(help="File encoding: utf-8 or utf-8-sig.")] = "utf-8",
    null_as: Annotated[str, typer.Option(help="How nulls are written in CSV.")] = "",
) -> None:
    """Generate several batches of SCHEMA where the schema drifts from batch to batch."""
    try:
        spec = load_schema(schema)
        problems = check_feasibility(spec)
        if problems:
            raise GenerationError("; ".join(problems))
        result_batches = run_drift(
            spec, batches=batches, seed=seed, ops_per_batch=ops_per_batch, enabled=parse_ops(ops)
        )
        options = ExportOptions(delimiter=delimiter, encoding=encoding, null_repr=null_as)
        result = export_drift(result_batches, out, fmt.value, options, seed=seed)
    except ERRORS as exc:
        raise _fail(str(exc)) from exc

    typer.echo(f"schema: {spec.name}   batches: {batches}   format: {fmt.value}   seed: {seed}")
    for batch in result_batches:
        typer.echo(f"{batch.name}: {len(batch.changes)} schema changes")
        for change in batch.changes:
            target = f"{change['table']}.{change.get('column', '')}".rstrip(".")
            extra = ""
            if "new_name" in change:
                extra = f" -> {change['new_name']}"
            elif "to_type" in change and "from_type" in change:
                extra = f" ({change['from_type']} -> {change['to_type']})"
            elif "to_type" in change:
                extra = f" ({change['to_type']})"
            typer.echo(f"  {change['op']:<16} {target}{extra}")
    for warning in result.warnings:
        typer.echo(f"warning: {warning}")
    typer.echo(f"wrote {len(result.paths)} files to {out}")


@app.command()
def profiles() -> None:
    """List the available purpose profiles."""
    typer.echo(f"{'profile':<18} {'mode':<10} {'scale':<7} {'format':<9} {'manifest':<9} purpose")
    for p in PROFILES.values():
        typer.echo(
            f"{p.name:<18} {p.mode:<10} {'x' + format(p.scale, 'g'):<7} {p.fmt:<9} "
            f"{'yes' if p.manifest else 'no':<9} {p.description}"
        )


@app.command()
def validate(schema: SchemaArg) -> None:
    """Check a schema file (structure, relationships, row counts) without generating data."""
    try:
        spec = load_schema(schema)
        order = generation_order(spec)
    except (CycleError, ValueError, yaml.YAMLError) as exc:
        raise _fail(str(exc)) from exc

    typer.echo(f"schema: {spec.name}")
    for table in spec.tables:
        typer.echo(f"  {table.name:<20} {table.rows:>8} rows, {len(table.columns)} columns")
    typer.echo("generation order: " + " -> ".join(order))
    problems = check_feasibility(spec)
    for problem in problems:
        typer.echo(f"problem: {problem}", err=True)
    if problems:
        raise typer.Exit(code=1)
    typer.echo("schema is valid")
