"""Multi-table generation engine.

Tables are generated parents-first. Foreign key columns are not generated
independently: they are assigned from the parent's key values so that every
child row points at a real parent and every parent gets between
min_children and max_children children.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from .generators import GenContext, generate_column
from .graph import generation_order
from .schema import ColumnSpec, Relationship, SchemaSpec

MAX_UNIQUE_ATTEMPTS = 25


class GenerationError(ValueError):
    pass


class CardinalityError(GenerationError):
    pass


class UniquenessError(GenerationError):
    pass


@dataclass
class GeneratedTable:
    name: str
    columns: dict[str, list[Any]]

    @property
    def n_rows(self) -> int:
        return len(next(iter(self.columns.values()))) if self.columns else 0

    def rows(self) -> Iterator[dict[str, Any]]:
        names = list(self.columns)
        for values in zip(*self.columns.values(), strict=True):
            yield dict(zip(names, values, strict=True))

    def head(self, n: int = 5) -> list[dict[str, Any]]:
        out = []
        for row in self.rows():
            out.append(row)
            if len(out) == n:
                break
        return out


GeneratedData = dict[str, GeneratedTable]


def _generate_values(col: ColumnSpec, n: int, seed: int, scope: str) -> list[Any]:
    values = generate_column(col, n, seed=seed, scope=scope)
    if not (col.primary_key or col.unique):
        return values

    seen: set[Any] = set()
    out: list[Any] = []

    def absorb(vals: list[Any]) -> None:
        for v in vals:
            if v not in seen:
                seen.add(v)
                out.append(v)

    absorb(values)
    attempt = 0
    while len(out) < n:
        attempt += 1
        if attempt > MAX_UNIQUE_ATTEMPTS:
            raise UniquenessError(
                f"could not generate {n} unique values for '{scope}.{col.name}' "
                f"(got {len(out)}); widen its range or use another generator"
            )
        extra = generate_column(
            col, (n - len(out)) * 2 + 10, seed=seed, scope=f"{scope}#retry{attempt}"
        )
        absorb(extra)
    return out[:n]


def _check_relationships(schema: SchemaSpec) -> None:
    seen_fk: set[tuple[str, str]] = set()
    for rel in schema.relationships:
        parent_col = schema.table(rel.parent_table).column(rel.parent_column)
        child_col = schema.table(rel.child_table).column(rel.child_column)
        if not (parent_col.primary_key or parent_col.unique):
            raise GenerationError(
                f"{rel.parent_table}.{rel.parent_column} is a parent key, so it must be "
                "primary_key or unique"
            )
        if parent_col.type != child_col.type:
            raise GenerationError(
                f"type mismatch: {rel.parent_table}.{rel.parent_column} is "
                f"{parent_col.type.value} but {rel.child_table}.{rel.child_column} is "
                f"{child_col.type.value}"
            )
        key = (rel.child_table, rel.child_column)
        if key in seen_fk:
            raise GenerationError(
                f"{rel.child_table}.{rel.child_column} is the child of more than one relationship"
            )
        seen_fk.add(key)


@dataclass
class CardinalityIssue:
    """A relationship whose row counts cannot satisfy its min/max children."""

    relationship: int
    message: str
    fix: dict[str, int]  # the min_children or max_children value that would make it work


def _cardinality_issue(
    index: int, rel: Relationship, parents: int, n_rows: int
) -> CardinalityIssue | None:
    lo, hi = rel.min_children, rel.max_children
    label = f"{rel.parent_table} -> {rel.child_table}"
    if n_rows < parents * lo:
        return CardinalityIssue(
            index,
            f"{label}: {rel.child_table} has {n_rows} rows, but each of the {parents} "
            f"{rel.parent_table} rows needs at least {lo} {rel.child_table} rows "
            f"(need >= {parents * lo}). Add rows to {rel.child_table}, lower min children, "
            "or remove the relationship.",
            {"min_children": n_rows // parents},
        )
    if n_rows > parents * hi:
        return CardinalityIssue(
            index,
            f"{label}: {rel.child_table} has {n_rows} rows, but each of the {parents} "
            f"{rel.parent_table} rows can have at most {hi} {rel.child_table} rows "
            f"(max {parents * hi}). Remove rows from {rel.child_table}, raise max children, "
            "or remove the relationship.",
            {"max_children": math.ceil(n_rows / parents)},
        )
    return None


def cardinality_issues(schema: SchemaSpec) -> list[CardinalityIssue]:
    """Row counts versus min/max children for every relationship, without generating."""
    issues = []
    for i, rel in enumerate(schema.relationships):
        parents = schema.table(rel.parent_table).rows
        n = schema.table(rel.child_table).rows
        issue = _cardinality_issue(i, rel, parents, n)
        if issue:
            issues.append(issue)
    return issues


def fix_cardinality(schema: SchemaSpec) -> tuple[SchemaSpec, list[str]]:
    """Widen min/max children just enough for the current row counts. Returns the fixed
    schema and a note per change."""
    fixed = schema.model_copy(deep=True)
    notes = []
    for issue in cardinality_issues(fixed):
        rel = fixed.relationships[issue.relationship]
        label = f"{rel.parent_table} -> {rel.child_table}"
        if "min_children" in issue.fix:
            rel.min_children = issue.fix["min_children"]
            notes.append(f"{label}: min_children lowered to {rel.min_children}")
        else:
            rel.max_children = issue.fix["max_children"]
            notes.append(f"{label}: max_children raised to {rel.max_children}")
    return fixed, notes


def _assign_children(
    parent_values: list[Any], n_rows: int, rel: Relationship, rng: Any
) -> list[Any]:
    parents = len(parent_values)
    lo, hi = rel.min_children, rel.max_children
    issue = _cardinality_issue(0, rel, parents, n_rows)
    if issue:
        raise CardinalityError(issue.message)

    counts = [lo] * parents
    remaining = n_rows - parents * lo
    cap = hi - lo
    if remaining:
        for slot in rng.sample(range(parents * cap), remaining):
            counts[slot // cap] += 1

    values: list[Any] = []
    for value, count in zip(parent_values, counts, strict=True):
        values.extend([value] * count)
    rng.shuffle(values)
    return values


def generate(schema: SchemaSpec, *, seed: int = 0) -> GeneratedData:
    """Generate clean, referentially valid data for every table in the schema."""
    _check_relationships(schema)
    by_child: dict[str, list[Relationship]] = defaultdict(list)
    for rel in schema.relationships:
        by_child[rel.child_table].append(rel)

    data: GeneratedData = {}
    for name in generation_order(schema):
        table = schema.table(name)
        fk = {r.child_column: r for r in by_child[name]}
        columns: dict[str, list[Any]] = {}
        for col in table.columns:
            if col.name in fk:
                rel = fk[col.name]
                ctx = GenContext.create(seed, name, f"fk:{col.name}")
                parent_values = data[rel.parent_table].columns[rel.parent_column]
                columns[col.name] = _assign_children(parent_values, table.rows, rel, ctx.rng)
            else:
                columns[col.name] = _generate_values(col, table.rows, seed, name)
        data[name] = GeneratedTable(name=name, columns=columns)

    return {t.name: data[t.name] for t in schema.tables}


def validate_data(schema: SchemaSpec, data: GeneratedData) -> list[str]:
    """Integrity check. Returns a list of problems (empty list = all good)."""
    problems: list[str] = []
    for table in schema.tables:
        gt = data[table.name]
        if gt.n_rows != table.rows:
            problems.append(f"{table.name}: expected {table.rows} rows, got {gt.n_rows}")
        for col in table.columns:
            if col.primary_key or col.unique:
                vals = gt.columns[col.name]
                if len(set(vals)) != len(vals):
                    problems.append(f"{table.name}.{col.name}: duplicate values in unique column")

    for rel in schema.relationships:
        parent_vals = data[rel.parent_table].columns[rel.parent_column]
        parent_set = set(parent_vals)
        child_vals = data[rel.child_table].columns[rel.child_column]
        label = f"{rel.parent_table}.{rel.parent_column} -> {rel.child_table}.{rel.child_column}"

        orphans = sum(1 for v in child_vals if v not in parent_set)
        if orphans:
            problems.append(f"{label}: {orphans} orphan rows (no matching parent)")

        counts = Counter(child_vals)
        too_few = sum(1 for p in parent_vals if counts.get(p, 0) < rel.min_children)
        too_many = sum(1 for p in parent_vals if counts.get(p, 0) > rel.max_children)
        if too_few:
            problems.append(
                f"{label}: {too_few} parents have fewer than {rel.min_children} children"
            )
        if too_many:
            problems.append(
                f"{label}: {too_many} parents have more than {rel.max_children} children"
            )
    return problems


def check_feasibility(schema: SchemaSpec) -> list[str]:
    """Check the declared row counts against min/max_children without generating anything."""
    return [issue.message for issue in cardinality_issues(schema)]
