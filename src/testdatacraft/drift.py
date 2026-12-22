"""Schema drift pack: several batches of the same dataset where the schema evolves
(columns added, dropped, renamed, retyped, reordered), the way real source systems change.

Keys (primary keys, parent keys, foreign keys) are never dropped, renamed or retyped, so
joins keep working across every batch.
"""

from __future__ import annotations

import calendar
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .engine import GeneratedData, GeneratedTable, generate
from .exporters import ExportOptions, ExportResult, export_dataset
from .generators import GenContext, derive_seed, generate_column
from .layers import protected_columns
from .schema import ColumnSpec, ColumnType, SchemaSpec

ALL_OPS = ("add_column", "drop_column", "rename_column", "change_type", "reorder_columns")
OP_ALIASES = {
    "add": "add_column",
    "drop": "drop_column",
    "rename": "rename_column",
    "type": "change_type",
    "reorder": "reorder_columns",
}


def parse_ops(text: str) -> tuple[str, ...]:
    """'add,rename' -> ('add_column', 'rename_column'). 'all' -> every operation."""
    if text.strip().lower() == "all":
        return ALL_OPS
    ops = []
    for part in text.split(","):
        key = part.strip().lower()
        op = OP_ALIASES.get(key, key)
        if op not in ALL_OPS:
            raise ValueError(
                f"unknown drift operation '{part.strip()}'. "
                f"use: all, {', '.join(OP_ALIASES)}"
            )
        if op not in ops:
            ops.append(op)
    if not ops:
        raise ValueError("no drift operations given")
    return tuple(ops)


def _epoch(value: Any) -> int:
    return calendar.timegm(value.timetuple())


# column type -> {transform name: (new type, conversion function)}
TRANSFORMS: dict[ColumnType, dict[str, tuple[ColumnType, Any]]] = {
    ColumnType.INT: {
        "to_text": (ColumnType.STRING, str),
        "to_float": (ColumnType.DECIMAL, float),
    },
    ColumnType.DECIMAL: {
        "to_text": (ColumnType.STRING, lambda v: format(v, "f")),
    },
    ColumnType.DATE: {
        "to_dmy_text": (ColumnType.STRING, lambda v: v.strftime("%d/%m/%Y")),
        "to_epoch": (ColumnType.INT, _epoch),
    },
    ColumnType.DATETIME: {
        "to_epoch": (ColumnType.INT, _epoch),
    },
    ColumnType.BOOL: {
        "to_int": (ColumnType.INT, int),
        "to_yes_no": (ColumnType.STRING, lambda v: "yes" if v else "no"),
    },
}

EXTRA_COLUMNS = [
    ColumnSpec(
        name="source_system", type=ColumnType.ENUM, params={"values": ["web", "mobile", "partner"]}
    ),
    ColumnSpec(name="is_verified", type=ColumnType.BOOL),
    ColumnSpec(name="loyalty_points", type=ColumnType.INT, params={"min": 0, "max": 500}),
    ColumnSpec(name="updated_at", type=ColumnType.DATETIME),
    ColumnSpec(name="discount_pct", type=ColumnType.DECIMAL, params={"min": 0, "max": 30}),
    ColumnSpec(name="remarks", type=ColumnType.STRING, generator="word"),
]


@dataclass
class Op:
    kind: str
    table: str
    column: str | None = None
    new_name: str | None = None
    transform: str | None = None
    old_type: ColumnType | None = None
    new_type: ColumnType | None = None
    spec: ColumnSpec | None = None
    position: int | None = None
    order: tuple[str, ...] | None = None

    def describe(self) -> dict[str, Any]:
        out: dict[str, Any] = {"table": self.table, "op": self.kind}
        if self.column is not None:
            out["column"] = self.column
        if self.new_name is not None:
            out["new_name"] = self.new_name
        if self.transform is not None:
            out["transform"] = self.transform
        if self.old_type is not None:
            out["from_type"] = self.old_type.value
        if self.new_type is not None:
            out["to_type"] = self.new_type.value
        if self.position is not None:
            out["position"] = self.position
        if self.order is not None:
            out["order"] = list(self.order)
        return out


SchemaCols = dict[str, list[ColumnSpec]]
TableCols = dict[str, dict[str, list[Any]]]


def _reorder(columns: dict[str, list[Any]], names: list[str]) -> dict[str, list[Any]]:
    return {n: columns[n] for n in names}


def apply_to_schema(cols: SchemaCols, op: Op) -> None:
    specs = cols[op.table]
    if op.kind == "add_column":
        assert op.spec is not None and op.position is not None
        specs.insert(op.position, op.spec)
    elif op.kind == "drop_column":
        cols[op.table] = [c for c in specs if c.name != op.column]
    elif op.kind == "rename_column":
        cols[op.table] = [
            c.model_copy(update={"name": op.new_name}) if c.name == op.column else c for c in specs
        ]
    elif op.kind == "change_type":
        cols[op.table] = [
            c.model_copy(update={"type": op.new_type, "generator": None, "params": {}})
            if c.name == op.column
            else c
            for c in specs
        ]
    elif op.kind == "reorder_columns":
        assert op.order is not None
        by_name = {c.name: c for c in specs}
        cols[op.table] = [by_name[n] for n in op.order]


def apply_to_data(tables: TableCols, op: Op, seed: int) -> None:
    columns = tables[op.table]
    if op.kind == "add_column":
        assert op.spec is not None and op.position is not None
        n = len(next(iter(columns.values())))
        values = generate_column(op.spec, n, seed=seed, scope=f"drift:{op.table}")
        items = list(columns.items())
        items.insert(op.position, (op.spec.name, values))
        tables[op.table] = dict(items)
    elif op.kind == "drop_column":
        del columns[op.column]
    elif op.kind == "rename_column":
        tables[op.table] = {
            (op.new_name if name == op.column else name): vals for name, vals in columns.items()
        }
    elif op.kind == "change_type":
        assert op.old_type is not None and op.transform is not None
        _, fn = TRANSFORMS[op.old_type][op.transform]
        columns[op.column] = [None if v is None else fn(v) for v in columns[op.column]]
    elif op.kind == "reorder_columns":
        assert op.order is not None
        tables[op.table] = _reorder(columns, list(op.order))


def _pick_extra(existing: list[str], rng: Any) -> ColumnSpec:
    free = [c for c in EXTRA_COLUMNS if c.name not in existing]
    if free:
        return rng.choice(free).model_copy(deep=True)
    k = 1
    while f"extra_{k}" in existing:
        k += 1
    return ColumnSpec(name=f"extra_{k}", type=ColumnType.INT, params={"min": 0, "max": 100})


def _new_name(name: str, table: str, existing: list[str], rng: Any) -> str:
    parts = name.split("_")
    camel = parts[0] + "".join(p.capitalize() for p in parts[1:])
    candidates = [camel, f"{name}_v2", f"{table}_{name}"]
    rng.shuffle(candidates)
    for cand in candidates:
        if cand != name and cand not in existing:
            return cand
    k = 3
    while f"{name}_v{k}" in existing:
        k += 1
    return f"{name}_v{k}"


def _make_op(
    kind: str, table: str, cols: SchemaCols, protected: set[tuple[str, str]], rng: Any
) -> Op | None:
    current = cols[table]
    names = [c.name for c in current]
    free = [c for c in current if (table, c.name) not in protected]

    if kind == "add_column":
        spec = _pick_extra(names, rng)
        return Op(kind, table, column=spec.name, spec=spec, position=rng.randint(0, len(current)),
                  new_type=spec.type)
    if kind == "drop_column":
        if len(current) <= 2 or not free:
            return None
        col = rng.choice(free)
        return Op(kind, table, column=col.name, old_type=col.type)
    if kind == "rename_column":
        if not free:
            return None
        col = rng.choice(free)
        return Op(kind, table, column=col.name, new_name=_new_name(col.name, table, names, rng))
    if kind == "change_type":
        options = [(c, t) for c in free for t in TRANSFORMS.get(c.type, {})]
        if not options:
            return None
        col, transform = rng.choice(options)
        return Op(kind, table, column=col.name, transform=transform, old_type=col.type,
                  new_type=TRANSFORMS[col.type][transform][0])
    if kind == "reorder_columns":
        if len(names) < 2:
            return None
        order = names[:]
        for _ in range(10):
            rng.shuffle(order)
            if order != names:
                return Op(kind, table, order=tuple(order))
        return None
    raise ValueError(f"unknown drift operation '{kind}'")


def plan_drift(
    schema: SchemaSpec,
    *,
    batches: int,
    seed: int = 0,
    ops_per_batch: int = 2,
    enabled: tuple[str, ...] = ALL_OPS,
) -> list[list[Op]]:
    """Decide which changes happen in each batch. Batch 1 is the unchanged baseline."""
    if batches < 1:
        raise ValueError("batches must be at least 1")
    if ops_per_batch < 0:
        raise ValueError("ops_per_batch cannot be negative")
    bad = [o for o in enabled if o not in ALL_OPS]
    if bad:
        raise ValueError(f"unknown drift operations: {bad}")

    protected = protected_columns(schema)
    cols: SchemaCols = {t.name: [c.model_copy(deep=True) for c in t.columns] for t in schema.tables}
    rng = GenContext.create(seed, "drift", "plan").rng
    tables = list(cols)

    plan: list[list[Op]] = [[]]
    for _ in range(1, batches):
        ops: list[Op] = []
        attempts = 0
        while len(ops) < ops_per_batch and attempts < 100:
            attempts += 1
            op = _make_op(rng.choice(enabled), rng.choice(tables), cols, protected, rng)
            if op is None:
                continue
            apply_to_schema(cols, op)
            ops.append(op)
        plan.append(ops)
    return plan


@dataclass
class DriftBatch:
    index: int
    schema: SchemaCols
    data: GeneratedData
    changes: list[dict[str, Any]]

    @property
    def name(self) -> str:
        return f"batch_{self.index:03d}"

    def schema_snapshot(self) -> dict[str, list[dict[str, str]]]:
        return {
            t: [{"name": c.name, "type": c.type.value} for c in specs]
            for t, specs in self.schema.items()
        }


def run_drift(
    schema: SchemaSpec,
    *,
    batches: int = 4,
    seed: int = 0,
    ops_per_batch: int = 2,
    enabled: tuple[str, ...] = ALL_OPS,
) -> list[DriftBatch]:
    """Generate every batch. Changes are cumulative: batch 3 contains batch 2's changes too."""
    plan = plan_drift(
        schema, batches=batches, seed=seed, ops_per_batch=ops_per_batch, enabled=enabled
    )
    cumulative: list[Op] = []
    result: list[DriftBatch] = []
    for i, new_ops in enumerate(plan, start=1):
        cumulative += new_ops
        batch_seed = derive_seed(seed, "batch", str(i))
        base = generate(schema, seed=batch_seed)
        tables: TableCols = {
            n: {c: list(v) for c, v in gt.columns.items()} for n, gt in base.items()
        }
        cols: SchemaCols = {
            t.name: [c.model_copy(deep=True) for c in t.columns] for t in schema.tables
        }
        for op in cumulative:
            apply_to_schema(cols, op)
            apply_to_data(tables, op, batch_seed)
        data = {n: GeneratedTable(name=n, columns=c) for n, c in tables.items()}
        result.append(DriftBatch(i, cols, data, [op.describe() for op in new_ops]))
    return result


def export_drift(
    batches: list[DriftBatch],
    out_dir: str | Path,
    fmt: str = "csv",
    options: ExportOptions | None = None,
    *,
    seed: int = 0,
) -> ExportResult:
    """Write batch_001/, batch_002/, ... and drift_manifest.json."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    result = ExportResult()
    entries = []
    for batch in batches:
        sub = export_dataset(batch.data, out / batch.name, fmt, options)
        result.paths += sub.paths
        result.warnings += sub.warnings
        entries.append(
            {
                "batch": batch.index,
                "directory": batch.name,
                "changes": batch.changes,
                "schema": batch.schema_snapshot(),
                "rows": {n: t.n_rows for n, t in batch.data.items()},
            }
        )
    manifest = out / "drift_manifest.json"
    manifest.write_text(
        json.dumps({"seed": seed, "batches": entries}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    result.paths.append(manifest)
    return result
