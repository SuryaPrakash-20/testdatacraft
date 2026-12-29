"""Command line interface:  tdc generate schema.yaml --profile pipeline_testing"""

from __future__ import annotations

import os
from enum import Enum
from importlib.util import find_spec
from pathlib import Path
from typing import Annotated

import typer
import yaml

from . import __version__, llm, templates
from .drift import export_drift, parse_ops, run_drift
from .engine import GenerationError, check_feasibility
from .engine import generate as generate_data
from .exporters import ExporterUnavailableError, ExportOptions, export_dataset
from .graph import CycleError, generation_order
from .infer import (
    describe_schema,
    infer_from_columns,
    infer_from_csvs,
    parse_table_spec,
    schema_to_yaml,
)
from .profiles import PROFILES, resolve_settings, scale_schema
from .quality import apply_quality
from .schema import SchemaSpec, load_schema

app = typer.Typer(
    help="TestDataCraft: purpose-driven test data for ETL / pipeline testing.",
    no_args_is_help=True,
    add_completion=False,
)

ERRORS = (
    llm.LLMError,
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


SchemaArg = Annotated[
    str, typer.Argument(help="Schema YAML file, or a built-in template name (see: tdc templates).")
]


SchemaFileOpt = Annotated[
    Path, typer.Option("--out", "-o", help="Where to write the schema file.")
]


def resolve_schema(ref: str) -> SchemaSpec:
    """A path to a schema file wins; otherwise the name of a built-in template."""
    path = Path(ref)
    if path.is_file():
        return load_schema(path)
    name = ref.removeprefix("template:")
    if name in templates.available():
        return templates.load_template(name)
    raise FileNotFoundError(
        f"'{ref}' is not a schema file or a built-in template "
        f"(templates: {', '.join(templates.available())})"
    )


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

        spec = scale_schema(resolve_schema(schema), settings.scale)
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
        spec = resolve_schema(schema)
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
        spec = resolve_schema(schema)
        order = generation_order(spec)
    except (CycleError, ValueError, FileNotFoundError, yaml.YAMLError) as exc:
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


@app.command("templates")
def list_templates() -> None:
    """List the built-in domain templates."""
    typer.echo(f"{'template':<16} {'tables':<7} description")
    for name in templates.available():
        spec = templates.load_template(name)
        typer.echo(f"{name:<16} {len(spec.tables):<7} {spec.description}")
    typer.echo("\nUse one directly: tdc generate hospital --profile demo")
    typer.echo("Or copy it to edit: tdc init hospital -o hospital.yaml")


@app.command()
def init(
    template: Annotated[str, typer.Argument(help="Template name (see: tdc templates).")],
    out: SchemaFileOpt = Path("schema.yaml"),
    force: Annotated[bool, typer.Option("--force", help="Overwrite an existing file.")] = False,
) -> None:
    """Copy a built-in template to a file so you can edit it."""
    try:
        text = templates.template_text(template)
    except ValueError as exc:
        raise _fail(str(exc)) from exc
    if out.exists() and not force:
        raise _fail(f"{out} already exists (use --force to overwrite)")
    out.write_text(text, encoding="utf-8")
    typer.echo(f"wrote {out}  (edit it, then: tdc generate {out})")


@app.command()
def infer(
    files: Annotated[
        list[Path] | None,
        typer.Argument(exists=True, dir_okay=False, help="Sample CSV files (one table each)."),
    ] = None,
    table: Annotated[
        list[str] | None,
        typer.Option("--table", "-t", help='Column names only, e.g. "orders=order_id,amount"'),
    ] = None,
    name: Annotated[str, typer.Option("--name", "-n", help="Schema name.")] = "inferred",
    rows: Annotated[
        int, typer.Option("--rows", min=1, help="Base row count for --table (children get more).")
    ] = 100,
    out: SchemaFileOpt = Path("schema.yaml"),
    force: Annotated[bool, typer.Option("--force", help="Overwrite an existing file.")] = False,
) -> None:
    """Guess a schema from sample CSV files and/or column names, and write it as YAML."""
    if not files and not table:
        raise _fail("give at least one sample CSV file or one --table name=col1,col2")
    try:
        if files and table:
            raise ValueError("use either sample CSV files or --table, not both")
        if files:
            schema = infer_from_csvs(name, list(files))
        else:
            specs = dict(parse_table_spec(t) for t in table or [])
            schema = infer_from_columns(name, specs, base_rows=rows)
        check = check_feasibility(schema)
        if check:
            raise GenerationError("; ".join(check))
    except ERRORS as exc:
        raise _fail(str(exc)) from exc
    # checked last, so mistakes in the input are reported before a name clash
    if out.exists() and not force:
        raise _fail(f"{out} already exists (use --force to overwrite)")
    out.write_text(schema_to_yaml(schema), encoding="utf-8")

    for line in describe_schema(schema):
        typer.echo(line)
    typer.echo(f"\nwrote {out}. Review the guesses, then: tdc generate {out}")



@app.command()
def suggest(
    description: Annotated[str, typer.Argument(help='e.g. "online clothing store in Chennai"')],
    out: SchemaFileOpt = Path("schema.yaml"),
    use_llm: Annotated[
        bool, typer.Option("--llm/--no-llm", help="Use the LLM when configured.")
    ] = True,
    force: Annotated[bool, typer.Option("--force", help="Overwrite an existing file.")] = False,
) -> None:
    """Suggest a schema from a plain-English description (LLM, else closest template)."""
    if out.exists() and not force:
        raise _fail(f"{out} already exists (use --force to overwrite)")
    try:
        result = llm.suggest(description, use_llm=use_llm)
        out.write_text(schema_to_yaml(result.schema), encoding="utf-8")
    except ERRORS as exc:
        raise _fail(str(exc)) from exc
    typer.echo(f"source: {result.source}")
    for note in result.notes:
        typer.echo(f"note: {note}")
    for line in describe_schema(result.schema):
        typer.echo(line)
    typer.echo(f"\nwrote {out}. Review it, then: tdc generate {out}")


@app.command()
def serve(
    host: Annotated[str, typer.Option(help="Interface to listen on (keep local).")] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="Port for the API and the React app.")] = 8000,
) -> None:
    """Run the REST API (and the built React app from web/dist, if present)."""
    if find_spec("fastapi") is None or find_spec("uvicorn") is None:
        raise _fail('the API needs FastAPI. Install it with: python -m pip install -e ".[api]"')
    import uvicorn

    typer.echo(f"API on http://{host}:{port}/api/health   (Ctrl+C to stop)")
    uvicorn.run("testdatacraft.api:app", host=host, port=port)


@app.command("llm-check")
def llm_check(
    ping: Annotated[
        bool, typer.Option("--ping/--no-ping", help="Send one tiny request to test the key.")
    ] = True,
) -> None:
    """Check the LLM setup (package, API key, connection) without printing the key."""
    status = llm.llm_status()
    key = llm.clean_api_key(os.environ.get("ANTHROPIC_API_KEY"))
    sdk = "installed" if find_spec("anthropic") else "NOT installed (pip install anthropic)"
    shown = f"set, {len(key)} characters, starts with {key[:10]!r}" if key else "NOT set"
    typer.echo(f"anthropic package : {sdk}")
    typer.echo(f"ANTHROPIC_API_KEY : {shown}")
    typer.echo(f"model             : {status['model']}")
    if not status["available"]:
        typer.echo(f"problem           : {status['reason']}", err=True)
        raise typer.Exit(code=1)
    if not ping:
        typer.echo("The setup looks right. Run without --no-ping to test the key.")
        return
    ok, message = llm.check_connection()
    typer.echo(message, err=not ok)
    if not ok:
        raise typer.Exit(code=1)
