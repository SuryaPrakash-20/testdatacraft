"""Table dependency graph: decides the order tables must be generated in
(parents before children)."""

from __future__ import annotations

from .schema import SchemaSpec


class CycleError(ValueError):
    """Raised when table relationships form a cycle."""


def generation_order(schema: SchemaSpec) -> list[str]:
    """Return table names in an order where every parent precedes its children.

    Deterministic: ties are broken by the order tables appear in the schema.
    """
    names = [t.name for t in schema.tables]
    parents: dict[str, set[str]] = {n: set() for n in names}
    for rel in schema.relationships:
        parents[rel.child_table].add(rel.parent_table)

    order: list[str] = []
    remaining = list(names)
    while remaining:
        ready = [n for n in remaining if parents[n] <= set(order)]
        if not ready:
            raise CycleError(f"circular table dependency among: {sorted(remaining)}")
        order.append(ready[0])
        remaining.remove(ready[0])
    return order
