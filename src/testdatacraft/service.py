"""Helpers shared by the REST API: loading, checking, generating and zipping."""

from __future__ import annotations

import io
import tempfile
import zipfile
from dataclasses import dataclass
from importlib.util import find_spec
from pathlib import Path
from typing import Any

import yaml

from .drift import export_drift, run_drift
from .engine import (
    GeneratedData,
    GeneratedTable,
    cardinality_issues,
    check_feasibility,
    generate,
)
from .exporters import ExportOptions, export_dataset
from .infer import infer_from_csvs, schema_to_yaml
from .layers import Manifest
from .profiles import Settings, resolve_settings, scale_schema
from .quality import apply_quality
from .schema import SchemaSpec, load_schema_from_dict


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


def check_schema_issues(schema: SchemaSpec) -> list[dict[str, Any]]:
    """Problems that would stop generation, as data. Relationship problems carry the index of
    the relationship and a `fix` (the min or max children value that would make it work)."""
    cardinality = cardinality_issues(schema)
    if cardinality:
        return [
            {"relationship": i.relationship, "message": i.message, "fix": i.fix}
            for i in cardinality
        ]
    try:
        tiny = scale_schema(schema, 0.05)
    except ValueError as exc:
        message = f"could not run the quick check: {exc}"
        return [{"relationship": None, "message": message, "fix": None}]
    try:
        generate(tiny, seed=0)
    except (ValueError, KeyError) as exc:
        return [{"relationship": None, "message": str(exc).strip("\'\""), "fix": None}]
    return []


def check_schema(schema: SchemaSpec) -> str | None:
    """Cheap dry run on a tiny copy of the schema. Returns an error message, or None if fine."""
    issues = check_schema_issues(schema)
    return "; ".join(i["message"] for i in issues) if issues else None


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


def schema_yaml(schema: SchemaSpec) -> str:
    return schema_to_yaml(schema)
