from __future__ import annotations

from typing import Any

from ..schema import ColumnSpec, ColumnType
from . import builtin  # noqa: F401  (registers built-in generators)
from .context import GenContext, derive_seed
from .registry import GENERATORS, UnknownGeneratorError, get_generator, register

_DEFAULT_BY_TYPE = {
    ColumnType.UUID: "uuid",
    ColumnType.INT: "int",
    ColumnType.DECIMAL: "decimal",
    ColumnType.STRING: "word",
    ColumnType.BOOL: "bool",
    ColumnType.DATE: "date",
    ColumnType.DATETIME: "datetime",
    ColumnType.ENUM: "enum",
}


def resolve_generator_name(col: ColumnSpec) -> str:
    if col.generator:
        return col.generator
    if col.primary_key and col.type == ColumnType.INT:
        return "sequence"
    return _DEFAULT_BY_TYPE[col.type]


def generate_column(col: ColumnSpec, n: int, *, seed: int, scope: str = "") -> list[Any]:
    """Generate n clean values for a column. Same (seed, scope, column) -> same data."""
    ctx = GenContext.create(seed, scope, col.name)
    return get_generator(resolve_generator_name(col))(ctx, col, n)


__all__ = [
    "GENERATORS",
    "GenContext",
    "UnknownGeneratorError",
    "derive_seed",
    "generate_column",
    "get_generator",
    "register",
    "resolve_generator_name",
]
