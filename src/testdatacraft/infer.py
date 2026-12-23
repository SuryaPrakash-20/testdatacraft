"""Schema inference: build a schema YAML from column names, or from sample CSV files.

Rule based (no AI): column names are matched against a rule table, and when sample values
are available they decide the type, ranges, enums and null rates. Primary keys and foreign
keys are detected by naming convention. The result is a *starting point* for the user to edit.
"""

from __future__ import annotations

import csv
import math
import re
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from typing import Any

import yaml

from .graph import CycleError
from .schema import ColumnSpec, ColumnType, Relationship, SchemaSpec, TableSpec

MAX_SAMPLE_ROWS = 10_000

Guess = dict[str, Any]  # keys: type, generator, params


def normalize(name: str) -> str:
    """CustomerName / customer-name / Customer Name -> customer_name."""
    name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name.strip())
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def _g(type_: str, generator: str | None = None, **params: Any) -> Guess:
    return {"type": ColumnType(type_), "generator": generator, "params": params}


def _enum(values: list[str], weights: list[int] | None = None) -> Guess:
    params: dict[str, Any] = {"values": values}
    if weights:
        params["weights"] = weights
    return {"type": ColumnType.ENUM, "generator": None, "params": params}


PERSON_PREFIXES = (
    "first|last|full|customer|patient|doctor|employee|student|user|contact|owner|manager|"
    "driver|nominee|guardian|teacher|author|member|applicant|borrower|agent|partner"
)

# (pattern on the normalized name, builder). First match wins, so order matters.
RULES: list[tuple[re.Pattern[str], Guess]] = [
    (re.compile(p), g)
    for p, g in [
        (r"e_?mail", _g("string", "email")),
        (r"(phone|mobile|contact_(no|number)|whatsapp|cell)", _g("string", "phone_in")),
        (r"(pin_?code|zip|postal)", _g("string", "pincode")),
        (r"upi", _g("string", "upi_id")),
        (r"(^|_)pan(_|$)", _g("string", "pan_number")),
        (r"ifsc", _g("string", "ifsc_code")),
        (r"account_(no|number|num)", _g("string", "account_number")),
        (r"(vehicle|registration|plate)(_(no|number|num))?$", _g("string", "vehicle_number")),
        (r"(url|website|link)$", _g("string", "url")),
        (r"job_title|designation|(^|_)role$|(^|_)position$", _g("string", "job_title")),
        (r"address|street|location$", _g("string", "address")),
        (
            r"(company|organi[sz]ation|employer|vendor|supplier|merchant|restaurant|hospital|"
            r"warehouse|school|college|bank|branch|store|shop)(_name)?$",
            _g("string", "company"),
        ),
        (rf"^name$|^({PERSON_PREFIXES})_?name$", _g("string", "person_name")),
        (r"(^|_)(city|town)$", _g("string", "city")),
        (r"(description|notes?|remarks?|comments?|reason|message|summary|bio|title)$",
         _g("string", "sentence")),
        # enums
        (r"order_status", _enum(["placed", "shipped", "delivered", "cancelled"], [10, 15, 70, 5])),
        (r"payment_status", _enum(["paid", "pending", "failed", "refunded"], [80, 10, 6, 4])),
        (r"appointment_status", _enum(["scheduled", "completed", "cancelled", "no_show"])),
        (r"(status|state|stage)$", _enum(["active", "inactive", "pending"], [70, 20, 10])),
        (r"gender|sex$", _enum(["male", "female", "other"], [48, 48, 4])),
        (r"payment_(method|mode)", _enum(["upi", "card", "cash", "netbanking"], [50, 20, 20, 10])),
        (r"priority", _enum(["low", "medium", "high"], [50, 35, 15])),
        (r"blood_(group|type)", _enum(["A+", "A-", "B+", "B-", "O+", "O-", "AB+", "AB-"])),
        (r"department", _enum(["engineering", "sales", "finance", "hr", "operations"])),
        (r"account_type", _enum(["savings", "current", "salary"], [70, 10, 20])),
        (r"vehicle_type", _enum(["bike", "van", "truck"])),
        (r"(channel|source)$", _enum(["web", "mobile", "partner"], [50, 40, 10])),
        (r"grade", _enum(["A", "B", "C", "D"], [25, 40, 25, 10])),
        (r"(category|type|kind|mode|segment|tier|plan)$",
         _enum(["standard", "premium", "basic"], [60, 20, 20])),
        # booleans
        (r"^(is|has|can|should)_|(flag|active|verified|enabled|deleted|available)$", _g("bool")),
        # dates
        (r"(dob|birth)", _g("date", None, start="1960-01-01", end="2008-12-31")),
        (r"(timestamp|datetime|_at$|_time$)", _g("datetime")),
        (r"(date|_on$|^doj$)", _g("date")),
        # numbers
        (r"(salary|ctc|income)", _g("decimal", None, min=15000, max=250000)),
        (r"balance", _g("decimal", None, min=0, max=500000)),
        (r"(price|mrp|cost|fee|charge|premium|rate)", _g("decimal", None, min=50, max=5000)),
        (r"(amount|total|payable|revenue|principal)", _g("decimal", None, min=100, max=10000)),
        (r"(discount|tax|percent|percentage|pct)", _g("decimal", None, min=0, max=30)),
        (r"(weight|distance|km)", _g("decimal", None, min=0.5, max=500)),
        (r"(rating|stars)", _g("int", None, min=1, max=5)),
        (r"(^|_)age$", _g("int", None, min=1, max=90)),
        (r"(quantity|qty)", _g("int", None, min=1, max=10)),
        (r"(stock|inventory|units|capacity)", _g("int", None, min=0, max=500)),
        (r"(score|marks)", _g("int", None, min=0, max=100)),
        (r"year", _g("int", None, min=2000, max=2026)),
        (r"(duration|minutes|months)", _g("int", None, min=5, max=240)),
        (r"(count|number_of|num_)", _g("int", None, min=0, max=100)),
        (r"(^id$|_id$)", _g("uuid")),
    ]
]

# generators whose output is digits/letters that look like numbers in a CSV
STRING_ONLY = {"phone_in", "pincode", "account_number", "pan_number", "ifsc_code", "upi_id"}
SEMANTIC_STRING = STRING_ONLY | {
    "email", "person_name", "city", "address", "company", "job_title", "url", "sentence",
    "vehicle_number",
}


def guess_from_name(name: str) -> Guess:
    norm = normalize(name)
    for pattern, guess in RULES:
        if pattern.search(norm):
            return {"type": guess["type"], "generator": guess["generator"],
                    "params": dict(guess["params"])}
    return _g("string", "word")


# ---------------------------------------------------------------- value based detection

INT_RE = re.compile(r"-?(0|[1-9]\d*)")
DEC_RE = re.compile(r"-?(0|[1-9]\d*)\.\d+")
UUID_RE = re.compile(r"[0-9a-fA-F]{8}-([0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}")
BOOL_SETS = [{"true", "false"}, {"yes", "no"}, {"y", "n"}]


def _parse_date(value: str) -> date | None:
    try:
        return date.fromisoformat(value) if len(value) == 10 else None
    except ValueError:
        return None


def _parse_datetime(value: str) -> datetime | None:
    if len(value) < 16:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _plausible(generator: str, values: list[str]) -> bool:
    """Does the name-based semantic guess fit the sample values?"""
    if generator == "email":
        return sum("@" in v for v in values) >= 0.8 * len(values)
    if generator == "phone_in":
        return sum(len(re.sub(r"\D", "", v)) >= 10 for v in values) >= 0.8 * len(values)
    if generator == "pincode":
        return sum(bool(re.fullmatch(r"\d{6}", v)) for v in values) >= 0.8 * len(values)
    return True


def guess_from_values(name: str, values: list[str | None]) -> tuple[Guess, bool, float]:
    """Returns (guess, nullable, null_pct)."""
    non_null = [v for v in values if v not in (None, "")]
    nulls = len(values) - len(non_null)
    nullable = nulls > 0
    null_pct = round(100 * nulls / len(values), 1) if values else 0.0
    name_guess = guess_from_name(name)
    if not non_null:
        return name_guess, False, 0.0

    gen = name_guess["generator"]
    if name_guess["type"] == ColumnType.STRING and gen in STRING_ONLY and _plausible(gen, non_null):
        return name_guess, nullable, null_pct

    lowered = {v.strip().lower() for v in non_null}
    if all(INT_RE.fullmatch(v) for v in non_null):
        nums = [int(v) for v in non_null]
        return _g("int", None, min=min(nums), max=max(nums)), nullable, null_pct
    if all(INT_RE.fullmatch(v) or DEC_RE.fullmatch(v) for v in non_null):
        nums_f = [float(v) for v in non_null]
        places = max((len(v.split(".")[1]) for v in non_null if "." in v), default=2)
        return (
            _g("decimal", None, min=min(nums_f), max=max(nums_f), places=min(places, 4)),
            nullable,
            null_pct,
        )
    if any(lowered <= s for s in BOOL_SETS) and not name_guess["type"] == ColumnType.UUID:
        positive = {"true", "yes", "y"}
        p_true = round(sum(v.strip().lower() in positive for v in non_null) / len(non_null), 2)
        return _g("bool", None, p_true=p_true), nullable, null_pct
    if all(UUID_RE.fullmatch(v) for v in non_null):
        return _g("uuid"), nullable, null_pct
    dates = [d for d in (_parse_date(v) for v in non_null) if d is not None]
    if len(dates) == len(non_null):
        guess = _g("date", None, start=min(dates).isoformat(), end=max(dates).isoformat())
        return guess, nullable, null_pct
    stamps = [t for t in (_parse_datetime(v) for v in non_null) if t is not None]
    if len(stamps) == len(non_null):
        guess = _g("datetime", None, start=min(stamps).isoformat(), end=max(stamps).isoformat())
        return guess, nullable, null_pct

    # text columns
    is_semantic = name_guess["type"] == ColumnType.STRING and gen in SEMANTIC_STRING
    if is_semantic and _plausible(gen, non_null):
        return name_guess, nullable, null_pct
    counts = Counter(non_null)
    few_values = len(counts) <= 10 and len(non_null) >= 3 * len(counts)
    named_enum = name_guess["type"] == ColumnType.ENUM and len(counts) <= 15
    if few_values or named_enum:
        ordered = counts.most_common()
        return (
            _enum([v for v, _ in ordered], [c for _, c in ordered]),
            nullable,
            null_pct,
        )
    return _g("string", "word"), nullable, null_pct


# ---------------------------------------------------------------- schema building

TableSample = dict[str, list[str | None]]  # column -> sample values (empty list = names only)


def _singular(word: str) -> str:
    if word.endswith("ies"):
        return word[:-3] + "y"
    if word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _pk_candidates(table: str) -> list[str]:
    t = normalize(table)
    return ["id", f"{t}_id", f"{_singular(t)}_id"]


def _find_pk(table: str, sample: TableSample) -> str | None:
    by_norm = {normalize(c): c for c in sample}
    for cand in _pk_candidates(table):
        col = by_norm.get(cand)
        if col is None:
            continue
        values = sample[col]
        if not values:
            return col
        if None not in values and "" not in values and len(set(values)) == len(values):
            return col
    return None


def _find_parent(table: str, column: str, pks: dict[str, str | None]) -> str | None:
    norm = normalize(column)
    for parent, pk in pks.items():
        if parent == table or pk is None:
            continue
        p = normalize(parent)
        if norm == normalize(pk) or norm in (f"{p}_id", f"{_singular(p)}_id"):
            return parent
    return None


def _spec(name: str, guess: Guess, nullable: bool, null_pct: float) -> ColumnSpec:
    return ColumnSpec(
        name=name,
        type=guess["type"],
        generator=guess["generator"],
        params=guess["params"],
        nullable=nullable,
        null_pct=null_pct if nullable else 0.0,
    )


def infer_schema(
    name: str,
    tables: dict[str, TableSample],
    *,
    row_counts: dict[str, int] | None = None,
    base_rows: int = 100,
) -> SchemaSpec:
    """Build a SchemaSpec from table -> column -> sample values.

    With no sample values (names only) row counts grow by 4x per relationship level.
    With samples, row counts default to the number of sample rows (pass row_counts to override).
    """
    pks = {t: _find_pk(t, cols) for t, cols in tables.items()}

    parents: dict[tuple[str, str], str] = {}
    for table, cols in tables.items():
        for col in cols:
            if col == pks[table]:
                continue
            parent = _find_parent(table, col, pks)
            if parent:
                parents[(table, col)] = parent

    # a table with no conventional key column: use its first *_id column that is not a foreign key
    linked = {(t, c) for (t, c) in parents}
    for table, cols in tables.items():
        if pks[table] is not None:
            continue
        for col, values in cols.items():
            unique = not values or (None not in values and len(set(values)) == len(values))
            if normalize(col).endswith("_id") and (table, col) not in linked and unique:
                pks[table] = col
                break

    columns: dict[str, list[ColumnSpec]] = {}
    for table, cols in tables.items():
        specs = []
        for col, values in cols.items():
            if values:
                guess, nullable, null_pct = guess_from_values(col, values)
            else:
                guess, nullable, null_pct = guess_from_name(col), False, 0.0
            spec = _spec(col, guess, nullable, null_pct)
            if col == pks[table]:
                spec = spec.model_copy(
                    update={"primary_key": True, "nullable": False, "null_pct": 0.0}
                )
                if not values:
                    spec = spec.model_copy(update={"type": ColumnType.UUID, "generator": None,
                                                   "params": {}})
            specs.append(spec)
        columns[table] = specs

    # foreign keys take the parent's key type; skip any link that would create a cycle
    by_name = {t: {c.name: c for c in specs} for t, specs in columns.items()}
    relationships: list[tuple[str, str, str, str]] = []
    for (table, col), parent in parents.items():
        parent_pk = by_name[parent][pks[parent]]  # type: ignore[index]
        candidate = [*relationships, (parent, pks[parent], table, col)]  # type: ignore[list-item]
        try:
            _order(list(tables), candidate)
        except CycleError:
            continue
        relationships = candidate
        child = by_name[table][col]
        by_name[table][col] = child.model_copy(
            update={"type": parent_pk.type, "generator": None, "params": {}}
        )
    columns = {t: [by_name[t][c.name] for c in specs] for t, specs in columns.items()}

    depth = _depths(list(tables), relationships)
    rows: dict[str, int] = {}
    for table, cols in tables.items():
        sample_rows = max((len(v) for v in cols.values()), default=0)
        if row_counts and table in row_counts:
            rows[table] = row_counts[table]
        elif sample_rows:
            rows[table] = sample_rows
        else:
            rows[table] = base_rows * 4 ** depth[table]

    rels = []
    for parent, parent_col, table, col in relationships:
        values = [v for v in tables[table][col] if v not in (None, "")]
        observed_max = max(Counter(values).values()) if values else 0
        per_parent = math.ceil(rows[table] / max(rows[parent], 1))
        rels.append(
            Relationship(
                parent_table=parent,
                parent_column=parent_col,
                child_table=table,
                child_column=col,
                min_children=0,
                max_children=max(observed_max * 2, per_parent * 2, 3 if values else 12),
            )
        )

    return SchemaSpec(
        name=name,
        tables=[TableSpec(name=t, rows=rows[t], columns=columns[t]) for t in tables],
        relationships=rels,
    )


def _order(names: list[str], rels: list[tuple[str, str, str, str]]) -> list[str]:
    """Parents-first order of table names; raises CycleError if the links form a cycle."""
    parent_of: dict[str, set[str]] = {n: set() for n in names}
    for parent, _, child, _ in rels:
        parent_of[child].add(parent)
    order: list[str] = []
    remaining = list(names)
    while remaining:
        ready = [n for n in remaining if parent_of[n] <= set(order)]
        if not ready:
            raise CycleError("cycle")
        order.append(ready[0])
        remaining.remove(ready[0])
    return order


def _depths(names: list[str], rels: list[tuple[str, str, str, str]]) -> dict[str, int]:
    depth = dict.fromkeys(names, 0)
    for table in _order(names, rels):
        for parent, _, child, _ in rels:
            if child == table:
                depth[table] = max(depth[table], depth[parent] + 1)
    return depth


# ---------------------------------------------------------------- inputs and outputs


def read_csv_sample(path: str | Path) -> tuple[TableSample, int]:
    """Read header + up to MAX_SAMPLE_ROWS rows. Returns (column -> values, total row count)."""
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.reader(fh)
        try:
            header = next(reader)
        except StopIteration:
            raise ValueError(f"{path}: file is empty") from None
        header = [h.strip() for h in header]
        if not all(header):
            raise ValueError(f"{path}: header has an empty column name")
        if len(set(header)) != len(header):
            raise ValueError(f"{path}: header has duplicate column names")
        sample: TableSample = {h: [] for h in header}
        total = 0
        for row in reader:
            total += 1
            if total > MAX_SAMPLE_ROWS:
                continue
            for i, h in enumerate(header):
                cell = row[i].strip() if i < len(row) else ""
                sample[h].append(cell if cell else None)
    if total == 0:
        raise ValueError(f"{path}: file has a header but no rows")
    return sample, total


def infer_from_csvs(name: str, files: list[Path]) -> SchemaSpec:
    tables: dict[str, TableSample] = {}
    counts: dict[str, int] = {}
    for path in files:
        table = normalize(path.stem) or "table"
        if table in tables:
            raise ValueError(f"two files map to the table name '{table}'")
        tables[table], counts[table] = read_csv_sample(path)
    return infer_schema(name, tables, row_counts=counts)


def infer_from_columns(name: str, tables: dict[str, list[str]], base_rows: int = 100) -> SchemaSpec:
    return infer_schema(
        name, {t: {c: [] for c in cols} for t, cols in tables.items()}, base_rows=base_rows
    )


def parse_table_spec(text: str) -> tuple[str, list[str]]:
    """'customers=customer_id,full_name,email' -> ('customers', [...])."""
    if "=" not in text:
        raise ValueError(f"table spec '{text}' must look like name=col1,col2,col3")
    table, cols = text.split("=", 1)
    columns = [c.strip() for c in cols.split(",") if c.strip()]
    if not table.strip() or not columns:
        raise ValueError(f"table spec '{text}' must look like name=col1,col2,col3")
    return table.strip(), columns


def schema_to_yaml(schema: SchemaSpec) -> str:
    data = schema.model_dump(mode="json", exclude_defaults=True)
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100)


def describe_schema(schema: SchemaSpec) -> list[str]:
    """Human readable summary so the user can review what was guessed."""
    fks = {(r.child_table, r.child_column): r.parent_table for r in schema.relationships}
    lines = []
    for table in schema.tables:
        lines.append(f"{table.name} ({table.rows} rows)")
        for col in table.columns:
            how = col.generator or col.type.value
            flags = []
            if col.primary_key:
                flags.append("primary key")
            if (table.name, col.name) in fks:
                flags.append(f"-> {fks[(table.name, col.name)]}")
            if col.nullable:
                flags.append(f"{col.null_pct:g}% null")
            extra = f"   [{', '.join(flags)}]" if flags else ""
            lines.append(f"  {col.name:<24} {col.type.value:<9} {how}{extra}")
    return lines

