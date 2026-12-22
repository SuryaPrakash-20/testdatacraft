from __future__ import annotations

from pathlib import Path

from ..engine import GeneratedData
from ..layers import Manifest
from . import csv_exporter, json_exporter, parquet_exporter  # noqa: F401  (register formats)
from .base import (
    EXPORTERS,
    ExportOptions,
    ExporterUnavailableError,
    ExportResult,
    UnknownFormatError,
    get_exporter,
)


def export_dataset(
    data: GeneratedData,
    out_dir: str | Path,
    fmt: str = "csv",
    options: ExportOptions | None = None,
    manifest: Manifest | None = None,
) -> ExportResult:
    """Write one file per table (plus manifest.json if given) into out_dir."""
    exporter = get_exporter(fmt)
    options = options or ExportOptions()
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    result = ExportResult()
    for name, table in data.items():
        path = out / f"{name}.{exporter.extension}"
        result.warnings += exporter.export(table, path, options)
        result.paths.append(path)
    if manifest is not None:
        path = out / "manifest.json"
        manifest.to_json(path)
        result.paths.append(path)
    return result


__all__ = [
    "EXPORTERS",
    "ExportOptions",
    "ExportResult",
    "ExporterUnavailableError",
    "UnknownFormatError",
    "export_dataset",
    "get_exporter",
]
