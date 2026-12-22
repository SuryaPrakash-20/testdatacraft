"""Ground-truth manifest: a record of every change the quality layers made,
so a pipeline's output can be checked against what was injected."""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Event:
    table: str
    row: int
    column: str
    layer: str  # null | dirty | outlier
    kind: str  # e.g. null, null_in_required, dmy_slash, extreme_high
    original: Any
    value: Any


@dataclass
class Manifest:
    seed: int
    mode: str
    row_counts: dict[str, dict[str, int]] = field(default_factory=dict)
    events: list[Event] = field(default_factory=list)
    duplicates: list[dict[str, Any]] = field(default_factory=list)

    def count(self, *, table: str | None = None, column: str | None = None,
              layer: str | None = None) -> int:
        return sum(
            1
            for e in self.events
            if (table is None or e.table == table)
            and (column is None or e.column == column)
            and (layer is None or e.layer == layer)
        )

    def summary(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for table, counts in self.row_counts.items():
            out[table] = {
                "rows_clean": counts["clean"],
                "rows_final": counts["final"],
                "duplicate_rows": sum(1 for d in self.duplicates if d["table"] == table),
                "columns": {},
            }
        per_col: dict[tuple[str, str], dict[str, int]] = defaultdict(lambda: defaultdict(int))
        for e in self.events:
            per_col[(e.table, e.column)][e.layer] += 1
        for (table, column), layers in per_col.items():
            out[table]["columns"][column] = dict(layers)
        return out

    def to_dict(self, *, include_events: bool = True) -> dict[str, Any]:
        data: dict[str, Any] = {
            "seed": self.seed,
            "mode": self.mode,
            "summary": self.summary(),
            "duplicates": self.duplicates,
        }
        if include_events:
            data["events"] = [
                {
                    "table": e.table,
                    "row": e.row,
                    "column": e.column,
                    "layer": e.layer,
                    "kind": e.kind,
                    "original": e.original,
                    "value": e.value,
                }
                for e in self.events
            ]
        return data

    def to_json(self, path: str | Path | None = None, *, include_events: bool = True) -> str:
        text = json.dumps(
            self.to_dict(include_events=include_events), indent=2, default=str, ensure_ascii=False
        )
        if path is not None:
            Path(path).write_text(text, encoding="utf-8")
        return text
