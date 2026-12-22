from __future__ import annotations

from decimal import Decimal

from ..generators import GenContext
from ..schema import ColumnType
from .common import LayerContext, pct_to_count, pick_rows


def apply_outliers(lc: LayerContext) -> None:
    pct = lc.config.outlier_pct
    if not pct:
        return
    for table in lc.schema.tables:
        cols = lc.tables[table.name]
        n = len(next(iter(cols.values())))
        k = pct_to_count(n, pct)
        if not k:
            continue
        for col in table.columns:
            if col.type not in (ColumnType.INT, ColumnType.DECIMAL):
                continue
            if (table.name, col.name) in lc.protected:
                continue
            vals = cols[col.name]
            base = max((abs(v) for v in vals if v is not None), default=1) or 1
            rng = GenContext.create(lc.seed, "quality", table.name, col.name, "outlier").rng
            for row in pick_rows(rng, n, k, lc.touched[(table.name, col.name)]):
                original = vals[row]
                if original is None:
                    continue
                if rng.random() < 0.5:
                    factor = rng.randint(10, 100)
                    if col.type == ColumnType.INT:
                        value = int(base) * factor
                    else:
                        quant = Decimal(1).scaleb(original.as_tuple().exponent)
                        value = (Decimal(base) * factor).quantize(quant)
                    kind = "extreme_high"
                else:
                    value = -abs(original) - (1 if col.type == ColumnType.INT else Decimal("1"))
                    kind = "negative"
                vals[row] = value
                lc.record(table.name, row, col.name, "outlier", kind, original, value)
