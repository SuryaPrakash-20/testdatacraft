import pytest

from testdatacraft.graph import CycleError, generation_order
from testdatacraft.schema import load_schema, load_schema_from_dict


def schema(tables: list[str], rels: list[tuple[str, str]]):
    return load_schema_from_dict(
        {
            "name": "s",
            "tables": [
                {"name": t, "rows": 1, "columns": [{"name": "id", "type": "int"}]} for t in tables
            ],
            "relationships": [
                {
                    "parent_table": p,
                    "parent_column": "id",
                    "child_table": c,
                    "child_column": "id",
                }
                for p, c in rels
            ],
        }
    )


def test_parent_before_child():
    s = schema(["orders", "customers"], [("customers", "orders")])
    assert generation_order(s) == ["customers", "orders"]


def test_chain():
    s = schema(["c", "b", "a"], [("a", "b"), ("b", "c")])
    assert generation_order(s) == ["a", "b", "c"]


def test_diamond():
    s = schema(["d", "b", "c", "a"], [("a", "b"), ("a", "c"), ("b", "d"), ("c", "d")])
    order = generation_order(s)
    assert order[0] == "a" and order[-1] == "d"
    assert set(order) == {"a", "b", "c", "d"}


def test_independent_tables_keep_schema_order():
    s = schema(["x", "y", "z"], [])
    assert generation_order(s) == ["x", "y", "z"]


def test_cycle_detected():
    s = schema(["a", "b"], [("a", "b"), ("b", "a")])
    with pytest.raises(CycleError):
        generation_order(s)


def test_example_schema_order():
    from pathlib import Path

    example = Path(__file__).parent.parent / "examples" / "food_delivery.yaml"
    assert generation_order(load_schema(example)) == ["customers", "orders"]
