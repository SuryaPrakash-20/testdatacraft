from __future__ import annotations

import csv
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from ..engine import GeneratedTable
from .base import Exporter, ExportOptions, register_exporter


def csv_value(value: Any, null_repr: str) -> str:
    if value is None:
        return null_repr
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value)


class CsvExporter(Exporter):
    name = "csv"
    extension = "csv"

    def export(self, table: GeneratedTable, path: Path, options: ExportOptions) -> list[str]:
        if len(options.delimiter) != 1:
            raise ValueError("delimiter must be a single character")
        with open(path, "w", newline="", encoding=options.encoding) as fh:
            writer = csv.writer(fh, delimiter=options.delimiter, lineterminator="\n")
            if options.header:
                writer.writerow(table.columns)
            for values in zip(*table.columns.values(), strict=True):
                writer.writerow([csv_value(v, options.null_repr) for v in values])
        return []


register_exporter(CsvExporter())
