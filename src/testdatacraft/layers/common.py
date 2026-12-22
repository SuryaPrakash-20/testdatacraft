from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any

from ..schema import SchemaSpec
from .manifest import Event, Manifest


def pct_to_count(n: int, pct: float) -> int:
    """How many of n rows a percentage covers. Any pct > 0 hits at least one row,
    so tiny tables still show the effect."""
    if pct <= 0 or n <= 0:
        return 0
    return min(n, max(1, round(n * pct / 100)))


def pick_rows(rng: random.Random, n: int, k: int, taken: set[int]) -> list[int]:
    """Pick k distinct row indices not already touched in this column."""
    if k <= 0:
        return []
    if not taken:
        return rng.sample(range(n), min(k, n))
    candidates = [i for i in range(n) if i not in taken]
    return rng.sample(candidates, min(k, len(candidates)))


def protected_columns(schema: SchemaSpec) -> set[tuple[str, str]]:
    """Keys are never corrupted, so joins keep working in every quality mode."""
    out: set[tuple[str, str]] = set()
    for table in schema.tables:
        for col in table.columns:
            if col.primary_key:
                out.add((table.name, col.name))
    for rel in schema.relationships:
        out.add((rel.parent_table, rel.parent_column))
        out.add((rel.child_table, rel.child_column))
    return out


@dataclass
class LayerContext:
    schema: SchemaSpec
    tables: dict[str, dict[str, list[Any]]]
    config: Any  # QualityConfig (kept untyped to avoid a circular import)
    seed: int
    manifest: Manifest
    protected: set[tuple[str, str]]
    touched: dict[tuple[str, str], set[int]]

    def record(self, table: str, row: int, column: str, layer: str, kind: str,
               original: Any, value: Any) -> None:
        self.touched[(table, column)].add(row)
        self.manifest.events.append(Event(table, row, column, layer, kind, original, value))
