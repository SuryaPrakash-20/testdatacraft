from __future__ import annotations

from ..generators import GenContext
from .common import LayerContext, pct_to_count, pick_rows


def apply_nulls(lc: LayerContext) -> None:
    if not lc.config.nulls:
        return
    for table in lc.schema.tables:
        cols = lc.tables[table.name]
        n = len(next(iter(cols.values())))
        for col in table.columns:
            if (table.name, col.name) in lc.protected:
                continue
            if col.nullable:
                pct, kind = (col.null_pct or lc.config.default_null_pct), "null"
            else:
                pct, kind = lc.config.required_null_pct, "null_in_required"
            k = pct_to_count(n, pct)
            if not k:
                continue
            rng = GenContext.create(lc.seed, "quality", table.name, col.name, "null").rng
            for row in pick_rows(rng, n, k, lc.touched[(table.name, col.name)]):
                original = cols[col.name][row]
                cols[col.name][row] = None
                lc.record(table.name, row, col.name, "null", kind, original, None)
