from __future__ import annotations

from pathlib import Path

from ..engine import GeneratedTable
from .base import Exporter, ExporterUnavailableError, ExportOptions, register_exporter


class ParquetExporter(Exporter):
    """Parquet is typed. A column holding mixed types (dirty data) cannot be typed,
    so it is written as strings and a warning is returned."""

    name = "parquet"
    extension = "parquet"

    def export(self, table: GeneratedTable, path: Path, options: ExportOptions) -> list[str]:
        try:
            import pyarrow as pa
            import pyarrow.parquet as pq
        except ImportError as exc:
            raise ExporterUnavailableError(
                "Parquet export needs pyarrow. Install it with: python -m pip install pyarrow"
            ) from exc

        warnings: list[str] = []
        arrays = {}
        for name, values in table.columns.items():
            if len({type(v) for v in values if v is not None}) > 1:
                values = [None if v is None else str(v) for v in values]
                warnings.append(
                    f"{table.name}.{name}: mixed types (dirty data), written to parquet as string"
                )
            arrays[name] = pa.array(values)
        pq.write_table(pa.table(arrays), path, compression=options.compression)
        return warnings


register_exporter(ParquetExporter())
