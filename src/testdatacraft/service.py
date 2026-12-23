"""UI-independent helpers used by the web app (and testable without Streamlit)."""

from __future__ import annotations

import io
import json
import math
import tempfile
import zipfile
from dataclasses import dataclass
from importlib.util import find_spec
from pathlib import Path
from typing import Any

import yaml

from . import templates
from .drift import export_drift, run_drift
from .engine import (
    GeneratedData,
    GeneratedTable,
    check_feasibility,
    generate,
)
from .exporters import ExportOptions, export_dataset
from .generators import GENERATORS
from .infer import infer_from_csvs, schema_to_yaml
from .layers import Manifest
from .profiles import Settings, resolve_settings, scale_schema
from .quality import apply_quality
from .schema import ColumnSpec, ColumnType, SchemaSpec, load_schema_from_dict


@dataclass
class GenerationResult:
    schema: SchemaSpec  # after scaling
    data: GeneratedData
    manifest: Manifest
    settings: Settings


def available_formats() -> list[str]:
    formats = ["csv", "json", "jsonl"]
    if find_spec("pyarrow") is not None:
        formats.append("parquet")
    return formats


def total_rows(schema: SchemaSpec) -> int:
    return sum(t.rows for t in schema.tables)


# ---------------------------------------------------------------- loading schemas


def load_uploaded_schema(raw: bytes) -> SchemaSpec:
    data = yaml.safe_load(raw.decode("utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("schema file must contain a mapping at the top level")
    return load_schema_from_dict(data)


def infer_from_uploads(files: list[tuple[str, bytes]], name: str = "inferred") -> SchemaSpec:
    """files: (file name, content) pairs of sample CSVs, one per table."""
    if not files:
        raise ValueError("upload at least one sample CSV file")
    with tempfile.TemporaryDirectory() as tmp:
        paths = []
        for file_name, content in files:
            path = Path(tmp) / Path(file_name).name
            path.write_bytes(content)
            paths.append(path)
        return infer_from_csvs(name, paths)


# ---------------------------------------------------------------- editing columns

EDITOR_FIELDS = [
    "name", "type", "generator", "params", "primary_key", "unique", "nullable", "null_pct",
    "dirty_pct",
]


def table_to_editor_rows(table: Any) -> list[dict[str, Any]]:
    return [
        {
            "name": c.name,
            "type": c.type.value,
            "generator": c.generator or "",
            "params": json.dumps(c.params) if c.params else "",
            "primary_key": c.primary_key,
            "unique": c.unique,
            "nullable": c.nullable,
            "null_pct": c.null_pct,
            "dirty_pct": c.dirty_pct,
        }
        for c in table.columns
    ]


def _clean(value: Any) -> Any:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    return value


def editor_rows_to_columns(rows: list[dict[str, Any]]) -> list[ColumnSpec]:
    """Turn edited table rows back into validated column specs (clear errors per row)."""
    columns = []
    for i, raw in enumerate(rows, start=1):
        row = {k: _clean(v) for k, v in raw.items()}
        label = f"column {i} ('{row.get('name') or ''}')"
        name = str(row.get("name") or "").strip()
        if not name:
            raise ValueError(f"column {i}: name is required")
        try:
            type_ = ColumnType(str(row.get("type") or "").strip())
        except ValueError:
            raise ValueError(
                f"{label}: type must be one of {', '.join(t.value for t in ColumnType)}"
            ) from None
        generator = str(row.get("generator") or "").strip() or None
        if generator and generator not in GENERATORS:
            raise ValueError(f"{label}: unknown generator '{generator}'")
        params_text = str(row.get("params") or "").strip()
        try:
            params = json.loads(params_text) if params_text else {}
        except json.JSONDecodeError as exc:
            raise ValueError(f"{label}: params must be valid JSON ({exc.msg})") from None
        if not isinstance(params, dict):
            raise ValueError(f"{label}: params must be a JSON object")
        try:
            columns.append(
                ColumnSpec(
                    name=name,
                    type=type_,
                    generator=generator,
                    params=params,
                    primary_key=bool(row.get("primary_key") or False),
                    unique=bool(row.get("unique") or False),
                    nullable=bool(row.get("nullable") or False),
                    null_pct=float(row.get("null_pct") or 0),
                    dirty_pct=float(row.get("dirty_pct") or 0),
                )
            )
        except ValueError as exc:
            raise ValueError(f"{label}: {_describe(exc)}") from None
    return columns


def _describe(exc: Exception) -> str:
    """One readable line from a pydantic validation error (or any other ValueError)."""
    errors = getattr(exc, "errors", None)
    if not callable(errors):
        return str(exc)
    parts = []
    for err in errors():
        message = str(err["msg"]).removeprefix("Value error, ")
        field = ".".join(str(x) for x in err["loc"] if not isinstance(x, int))
        parts.append(f"{field}: {message}" if field else message)
    return "; ".join(parts) or "invalid value"


def with_edited_table(
    schema: SchemaSpec, table_name: str, rows: int, columns: list[ColumnSpec]
) -> SchemaSpec:
    """Return a new, fully validated schema with one table replaced."""
    data = schema.model_dump()
    for table in data["tables"]:
        if table["name"] == table_name:
            table["rows"] = rows
            table["columns"] = [c.model_dump() for c in columns]
    try:
        return SchemaSpec.model_validate(data)
    except ValueError as exc:
        raise ValueError(f"table '{table_name}': {_describe(exc)}") from None


def check_schema(schema: SchemaSpec) -> str | None:
    """Cheap dry run on a tiny copy of the schema. Returns an error message, or None if fine."""
    problems = check_feasibility(schema)
    if problems:
        return "; ".join(problems)
    try:
        tiny = scale_schema(schema, 0.05)
    except ValueError as exc:
        return f"could not run the quick check: {exc}"
    try:
        generate(tiny, seed=0)
    except (ValueError, KeyError) as exc:
        return str(exc).strip("'\"")
    return None


# ---------------------------------------------------------------- generating


def run_generation(
    schema: SchemaSpec,
    *,
    profile: str | None = None,
    mode: str | None = None,
    fmt: str | None = None,
    scale: float | None = None,
    manifest: bool | None = None,
    seed: int = 42,
) -> GenerationResult:
    settings = resolve_settings(profile, mode=mode, fmt=fmt, manifest=manifest, scale=scale)
    spec = scale_schema(schema, settings.scale)
    problems = check_feasibility(spec)
    if problems:
        raise ValueError("; ".join(problems))
    clean = generate(spec, seed=seed)
    data, man = apply_quality(spec, clean, settings.mode, seed=seed)
    return GenerationResult(spec, data, man, settings)


def build_zip(
    result: GenerationResult, fmt: str, options: ExportOptions | None = None
) -> tuple[bytes, list[str]]:
    """All table files (+ manifest.json when enabled) in one zip. Returns (bytes, warnings)."""
    with tempfile.TemporaryDirectory() as tmp:
        exported = export_dataset(
            result.data,
            tmp,
            fmt,
            options,
            result.manifest if result.settings.manifest else None,
        )
        return _zip_folder(Path(tmp)), exported.warnings


def build_drift_zip(
    schema: SchemaSpec,
    *,
    batches: int,
    ops_per_batch: int,
    enabled: tuple[str, ...],
    seed: int,
    fmt: str,
) -> tuple[bytes, list[str]]:
    result_batches = run_drift(
        schema, batches=batches, seed=seed, ops_per_batch=ops_per_batch, enabled=enabled
    )
    with tempfile.TemporaryDirectory() as tmp:
        exported = export_drift(result_batches, tmp, fmt, seed=seed)
        return _zip_folder(Path(tmp)), exported.warnings


def _zip_folder(folder: Path) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                zf.write(path, path.relative_to(folder).as_posix())
    return buffer.getvalue()


# ---------------------------------------------------------------- display helpers


def display_columns(table: GeneratedTable, n: int = 20) -> dict[str, list[Any]]:
    """First n rows as plain values a dataframe can show (mixed-type columns become text)."""
    out: dict[str, list[Any]] = {}
    for name, values in table.columns.items():
        head = values[:n]
        kinds = {type(v) for v in head if v is not None}
        if kinds <= {int} or kinds <= {str} or kinds <= {bool} or kinds <= {float}:
            out[name] = list(head)
        else:
            out[name] = [None if v is None else str(v) for v in head]
    return out


def template_schema(name: str) -> SchemaSpec:
    return templates.load_template(name)


def schema_yaml(schema: SchemaSpec) -> str:
    return schema_to_yaml(schema)
