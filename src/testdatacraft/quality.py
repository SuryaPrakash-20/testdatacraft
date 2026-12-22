"""Quality modes. Clean data comes from the engine; this module decides what
(if anything) gets broken on purpose, and records it in a manifest."""

from __future__ import annotations

from collections import defaultdict
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from .engine import GeneratedData, GeneratedTable
from .layers import (
    LayerContext,
    Manifest,
    apply_dirty,
    apply_duplicates,
    apply_nulls,
    apply_outliers,
    protected_columns,
)
from .schema import SchemaSpec


class QualityMode(str, Enum):
    CLEAN = "clean"
    REALISTIC = "realistic"
    MIXED = "mixed"
    CUSTOM = "custom"


class QualityConfig(BaseModel):
    mode: QualityMode = QualityMode.CLEAN
    nulls: bool = False
    # applies to nullable columns that have no null_pct of their own
    default_null_pct: float = Field(default=0, ge=0, le=100)
    required_null_pct: float = Field(default=0, ge=0, le=100)  # nulls in NOT NULL columns
    dirty: bool = False
    default_dirty_pct: float = Field(default=0, ge=0, le=100)  # columns with no own dirty_pct
    outlier_pct: float = Field(default=0, ge=0, le=100)
    duplicate_pct: float = Field(default=0, ge=0, le=100)

    @classmethod
    def preset(cls, mode: str | QualityMode) -> QualityConfig:
        mode = QualityMode(mode)
        if mode == QualityMode.CLEAN:
            return cls(mode=mode)
        if mode == QualityMode.REALISTIC:
            return cls(mode=mode, nulls=True)
        if mode == QualityMode.MIXED:
            return cls(
                mode=mode,
                nulls=True,
                default_null_pct=3,
                required_null_pct=1,
                dirty=True,
                default_dirty_pct=3,
                outlier_pct=1,
                duplicate_pct=1,
            )
        raise ValueError("custom mode needs an explicit QualityConfig(mode='custom', ...)")


def apply_quality(
    schema: SchemaSpec,
    data: GeneratedData,
    config: str | QualityMode | QualityConfig = "mixed",
    *,
    seed: int = 0,
) -> tuple[GeneratedData, Manifest]:
    """Return (modified copy of data, manifest). The input data is never mutated.

    Keys (primary keys, parent keys, foreign keys) are never corrupted, so joins
    keep working. Layer order: outliers, dirty, nulls, duplicates. A cell is
    touched by at most one layer.
    """
    cfg = config if isinstance(config, QualityConfig) else QualityConfig.preset(config)
    manifest = Manifest(seed=seed, mode=cfg.mode.value)
    tables = {name: {c: list(v) for c, v in gt.columns.items()} for name, gt in data.items()}
    manifest.row_counts = {
        name: {"clean": gt.n_rows, "final": gt.n_rows} for name, gt in data.items()
    }

    lc = LayerContext(
        schema=schema,
        tables=tables,
        config=cfg,
        seed=seed,
        manifest=manifest,
        protected=protected_columns(schema),
        touched=defaultdict(set),
    )
    apply_outliers(lc)
    apply_dirty(lc)
    apply_nulls(lc)
    apply_duplicates(lc)

    out: GeneratedData = {}
    for name, cols in tables.items():
        out[name] = GeneratedTable(name=name, columns=cols)
        manifest.row_counts[name]["final"] = out[name].n_rows
    return out, manifest


def profile_data(data: GeneratedData) -> dict[str, dict[str, dict[str, Any]]]:
    """Per-column summary: row count, nulls and the mix of Python types present."""
    from collections import Counter

    report: dict[str, dict[str, dict[str, Any]]] = {}
    for name, gt in data.items():
        cols: dict[str, dict[str, Any]] = {}
        for col, vals in gt.columns.items():
            nulls = sum(1 for v in vals if v is None)
            cols[col] = {
                "rows": len(vals),
                "nulls": nulls,
                "null_pct": round(100 * nulls / len(vals), 2) if vals else 0.0,
                "types": dict(Counter(type(v).__name__ for v in vals if v is not None)),
            }
        report[name] = cols
    return report
