from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from ..engine import GeneratedTable
from .base import ExportOptions, Exporter, register_exporter


def _default(obj: Any) -> Any:
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, Decimal):
        return str(obj)  # keep exact precision
    return str(obj)


class JsonExporter(Exporter):
    """A single JSON array of records."""

    name = "json"
    extension = "json"

    def export(self, table: GeneratedTable, path: Path, options: ExportOptions) -> list[str]:
        with open(path, "w", encoding=options.encoding) as fh:
            fh.write("[")
            for i, row in enumerate(table.rows()):
                fh.write(",\n " if i else "\n ")
                fh.write(json.dumps(row, default=_default, ensure_ascii=False))
            fh.write("\n]\n")
        return []


class JsonlExporter(Exporter):
    """One JSON record per line (good for streaming ingestion tests)."""

    name = "jsonl"
    extension = "jsonl"

    def export(self, table: GeneratedTable, path: Path, options: ExportOptions) -> list[str]:
        with open(path, "w", encoding=options.encoding) as fh:
            for row in table.rows():
                fh.write(json.dumps(row, default=_default, ensure_ascii=False) + "\n")
        return []


register_exporter(JsonExporter())
register_exporter(JsonlExporter())
