"""Purpose profiles: one name that bundles quality mode, row scale, format and manifest
settings, so users pick *why* they need data instead of tuning every option."""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel, Field

from .graph import generation_order
from .schema import SchemaSpec


class Profile(BaseModel):
    name: str
    description: str
    mode: str = "clean"
    scale: float = Field(default=1.0, gt=0)
    fmt: str = "csv"
    manifest: bool = True


PROFILES: dict[str, Profile] = {
    p.name: p
    for p in [
        Profile(
            name="demo",
            description="Clean, realistic-looking data for demos and dashboards.",
            mode="clean",
            manifest=False,
        ),
        Profile(
            name="functional",
            description="Fully valid data for happy-path functional testing.",
            mode="clean",
            manifest=False,
        ),
        Profile(
            name="pipeline_testing",
            description="Mixed data (nulls, dirty values, outliers, duplicates) + manifest.",
            mode="mixed",
        ),
        Profile(
            name="load_testing",
            description="Large volume of clean data (100x rows), Parquet when available.",
            mode="clean",
            scale=100,
            fmt="parquet",
            manifest=False,
        ),
    ]
}


@dataclass
class Settings:
    profile: str | None
    mode: str
    fmt: str
    manifest: bool
    scale: float
    fmt_from_user: bool


def resolve_settings(
    profile: str | None = None,
    *,
    mode: str | None = None,
    fmt: str | None = None,
    manifest: bool | None = None,
    scale: float | None = None,
) -> Settings:
    """Profile values are the defaults; anything passed explicitly wins."""
    if profile is None:
        base = Profile(name="default", description="")
    else:
        try:
            base = PROFILES[profile]
        except KeyError:
            raise ValueError(
                f"unknown profile '{profile}'. available: {', '.join(sorted(PROFILES))}"
            ) from None
    return Settings(
        profile=profile,
        mode=mode if mode is not None else base.mode,
        fmt=fmt if fmt is not None else base.fmt,
        manifest=manifest if manifest is not None else base.manifest,
        scale=scale if scale is not None else base.scale,
        fmt_from_user=fmt is not None,
    )


def scale_schema(schema: SchemaSpec, factor: float) -> SchemaSpec:
    """Multiply every table's row count, keeping parent/child cardinality satisfiable."""
    if factor <= 0:
        raise ValueError("scale must be greater than 0")
    if factor == 1:
        return schema

    scaled = schema.model_copy(deep=True)
    rows = {t.name: max(1, round(t.rows * factor)) for t in scaled.tables}
    for name in generation_order(scaled):
        lo, hi = 0, None
        for rel in scaled.relationships:
            if rel.child_table != name:
                continue
            parents = rows[rel.parent_table]
            lo = max(lo, parents * rel.min_children)
            cap = parents * rel.max_children
            hi = cap if hi is None else min(hi, cap)
        if hi is not None:
            if lo > hi:
                raise ValueError(
                    f"cannot scale by {factor}: no row count for '{name}' satisfies "
                    "its relationships"
                )
            rows[name] = min(max(rows[name], lo), hi)
    for table in scaled.tables:
        table.rows = rows[table.name]
    return scaled
