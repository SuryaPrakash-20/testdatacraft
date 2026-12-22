from __future__ import annotations

from ..generators import GenContext
from .common import LayerContext, pct_to_count


def apply_duplicates(lc: LayerContext) -> None:
    """Re-deliver some rows: exact copies are appended after the original rows,
    so original row indices (used by the manifest) never shift."""
    pct = lc.config.duplicate_pct
    if not pct:
        return
    for table in lc.schema.tables:
        cols = lc.tables[table.name]
        n = len(next(iter(cols.values())))
        k = pct_to_count(n, pct)
        if not k:
            continue
        rng = GenContext.create(lc.seed, "quality", table.name, "duplicates").rng
        sources = sorted(rng.sample(range(n), k))
        for values in cols.values():
            values.extend(values[i] for i in sources)
        for offset, source in enumerate(sources):
            lc.manifest.duplicates.append(
                {"table": table.name, "row": n + offset, "source_row": source}
            )
