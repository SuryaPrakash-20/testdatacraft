"""Command line interface:  tdc generate schema.yaml --mode mixed --format csv"""

from __future__ import annotations

from enum import Enum
from pathlib import Path
from typing import Annotated

import typer
import yaml

from . import __version__
from .engine import GenerationError, check_feasibility
from .engine import generate as generate_data
from .exporters import ExporterUnavailableError, ExportOptions, export_dataset
from .graph import CycleError, generation_order
from .quality import apply_quality
from .schema import load_schema

app = typer.Typer(
    help="TestDataCraft: purpose-driven test data for ETL / pipeline testing.",
    no_args_is_help=True,
    add_completion=False,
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


@app.command()
def generate(
    schema: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="Schema YAML file.")],
    mode: Annotated[Mode, typer.Option("--mode", "-m", help="Data quality mode.")] = Mode.clean,
    fmt: Annotated[Fmt, typer.Option("--format", "-f", help="Output file format.")] = Fmt.csv,
    seed: Annotated[int, typer.Option("--seed", "-s", help="Same seed = same data.")] = 42,
    out: Annotated[Path, typer.Option("--out", "-o", help="Output folder.")] = Path("output"),
    delimiter: Annotated[str, typer.Option(help="CSV delimiter (one character).")] = ",",
    encoding: Annotated[str, typer.Option(help="File encoding: utf-8 or utf-8-sig.")] = "utf-8",
    null_as: Annotated[str, typer.Option(help="How nulls are written in CSV.")] = "",
    manifest: Annotated[
        bool, typer.Option("--manifest/--no-manifest", help="Write manifest.json.")
    ] = True,
) -> None:
    """Generate test data for every table in SCHEMA and write it to a folder."""
    try:
        spec = load_schema(schema)
        problems = check_feasibility(spec)
        if problems:
            raise GenerationError("; ".join(problems))
        clean = generate_data(spec, seed=seed)
        data, man = apply_quality(spec, clean, mode.value, seed=seed)
        options = ExportOptions(delimiter=delimiter, encoding=encoding, null_repr=null_as)
        result = export_dataset(data, out, fmt.value, options, man if manifest else None)
    except (GenerationError, CycleError, ExporterUnavailableError, ValueError,
            FileNotFoundError, yaml.YAMLError) as exc:
        raise _fail(str(exc)) from exc

    typer.echo(f"schema: {spec.name}   mode: {mode.value}   format: {fmt.value}   seed: {seed}")
    for name, table in data.items():
        typer.echo(f"  {name:<20} {table.n_rows:>8} rows")
    if man.events or man.duplicates:
        typer.echo(
            f"injected: {len(man.events)} cell changes, {len(man.duplicates)} duplicate rows"
        )
    for warning in result.warnings:
        typer.echo(f"warning: {warning}")
    typer.echo(f"wrote {len(result.paths)} files to {out}")


@app.command()
def validate(
    schema: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="Schema YAML file.")],
) -> None:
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
