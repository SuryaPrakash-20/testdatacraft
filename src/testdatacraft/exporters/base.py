from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path

from ..engine import GeneratedTable


class UnknownFormatError(ValueError):
    pass


class ExporterUnavailableError(RuntimeError):
    """The format is known but an optional dependency is missing."""


@dataclass
class ExportOptions:
    delimiter: str = ","
    encoding: str = "utf-8"
    null_repr: str = ""  # how None is written in CSV
    header: bool = True
    compression: str = "snappy"  # parquet


@dataclass
class ExportResult:
    paths: list[Path] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class Exporter(ABC):
    name: str
    extension: str

    @abstractmethod
    def export(self, table: GeneratedTable, path: Path, options: ExportOptions) -> list[str]:
        """Write the table to path. Returns a list of warnings (may be empty)."""


EXPORTERS: dict[str, Exporter] = {}


def register_exporter(exporter: Exporter) -> Exporter:
    EXPORTERS[exporter.name] = exporter
    return exporter


def get_exporter(name: str) -> Exporter:
    try:
        return EXPORTERS[name]
    except KeyError:
        raise UnknownFormatError(
            f"unknown format '{name}'. available: {sorted(EXPORTERS)}"
        ) from None
