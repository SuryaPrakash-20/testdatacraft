from collections import Counter
from pathlib import Path

import pytest

from testdatacraft.engine import (
    CardinalityError,
    GenerationError,
    UniquenessError,
    check_feasibility,
    generate,
    validate_data,
)
from testdatacraft.schema import load_schema, load_schema_from_dict

EXAMPLES = Path(__file__).parent.parent / "examples"


def make(tables, rels=()):
    return load_schema_from_dict({"name": "s", "tables": tables, "relationships": list(rels)})


def pk(name="id", type="int"):
    return {"name": name, "type": type, "primary_key": True}


def rel(parent, child, pcol="id", ccol=None, lo=0, hi=10):
    return {
        "parent_table": parent,
        "parent_column": pcol,
        "child_table": child,
        "child_column": ccol or f"{parent}_id",
        "min_children": lo,
        "max_children": hi,
    }


def parent_child(parents=10, children=30, lo=0, hi=10):
    return make(
        [
            {"name": "p", "rows": parents, "columns": [pk()]},
            {"name": "c", "rows": children, "columns": [pk(), {"name": "p_id", "type": "int"}]},
        ],
        [rel("p", "c", ccol="p_id", lo=lo, hi=hi)],
    )


@pytest.mark.parametrize("name", ["food_delivery", "ecommerce"])
def test_examples_generate_and_validate(name):
    schema = load_schema(EXAMPLES / f"{name}.yaml")
    data = generate(schema, seed=42)
    assert {t.name: data[t.name].n_rows for t in schema.tables} == {
        t.name: t.rows for t in schema.tables
    }
    assert validate_data(schema, data) == []


def test_every_fk_value_exists_in_parent():
    schema = parent_child()
    data = generate(schema, seed=1)
    parents = set(data["p"].columns["id"])
    assert set(data["c"].columns["p_id"]) <= parents


@pytest.mark.parametrize("lo,hi", [(0, 5), (2, 4), (3, 3), (1, 10)])
def test_cardinality_bounds(lo, hi):
    schema = parent_child(parents=10, children=30, lo=lo, hi=hi)
    data = generate(schema, seed=5)
    counts = Counter(data["c"].columns["p_id"])
    for parent_id in data["p"].columns["id"]:
        assert lo <= counts.get(parent_id, 0) <= hi


def test_exact_cardinality_when_min_equals_max():
    schema = parent_child(parents=10, children=30, lo=3, hi=3)
    counts = Counter(generate(schema, seed=1)["c"].columns["p_id"])
    assert set(counts.values()) == {3}


def test_too_few_child_rows_raises():
    with pytest.raises(CardinalityError):
        generate(parent_child(parents=10, children=5, lo=1, hi=10))


def test_too_many_child_rows_raises():
    with pytest.raises(CardinalityError):
        generate(parent_child(parents=10, children=100, lo=0, hi=5))


def test_same_seed_same_data_different_seed_differs():
    schema = load_schema(EXAMPLES / "ecommerce.yaml")
    a, b, c = generate(schema, seed=1), generate(schema, seed=1), generate(schema, seed=2)
    assert a["orders"].columns == b["orders"].columns
    assert a["orders"].columns != c["orders"].columns


def test_children_are_not_sorted_by_parent():
    schema = parent_child(parents=50, children=500, lo=0, hi=20)
    child_fk = generate(schema, seed=3)["c"].columns["p_id"]
    assert child_fk != sorted(child_fk)


def test_table_with_two_parents():
    schema = load_schema(EXAMPLES / "ecommerce.yaml")
    data = generate(schema, seed=9)
    items = data["order_items"].columns
    assert set(items["order_id"]) <= set(data["orders"].columns["order_id"])
    assert set(items["product_id"]) <= set(data["products"].columns["product_id"])
    per_order = Counter(items["order_id"])
    assert all(1 <= per_order[o] <= 6 for o in data["orders"].columns["order_id"])


def test_three_level_chain():
    schema = make(
        [
            {"name": "a", "rows": 5, "columns": [pk()]},
            {"name": "b", "rows": 15, "columns": [pk(), {"name": "a_id", "type": "int"}]},
            {"name": "c", "rows": 45, "columns": [pk(), {"name": "b_id", "type": "int"}]},
        ],
        [rel("a", "b", lo=1, hi=5), rel("b", "c", lo=1, hi=5)],
    )
    assert validate_data(schema, generate(schema, seed=1)) == []


def test_parent_key_must_be_unique():
    schema = make(
        [
            {"name": "p", "rows": 5, "columns": [{"name": "id", "type": "int"}]},
            {"name": "c", "rows": 5, "columns": [{"name": "p_id", "type": "int"}]},
        ],
        [rel("p", "c", ccol="p_id")],
    )
    with pytest.raises(GenerationError):
        generate(schema)


def test_fk_type_mismatch_rejected():
    schema = make(
        [
            {"name": "p", "rows": 5, "columns": [pk()]},
            {"name": "c", "rows": 5, "columns": [{"name": "p_id", "type": "string"}]},
        ],
        [rel("p", "c", ccol="p_id")],
    )
    with pytest.raises(GenerationError):
        generate(schema)


def test_unique_column_has_no_duplicates():
    schema = make(
        [
            {
                "name": "t",
                "rows": 3000,
                "columns": [pk(), {"name": "email", "type": "string", "generator": "email", "unique": True}],
            }
        ]
    )
    emails = generate(schema, seed=1)["t"].columns["email"]
    assert len(set(emails)) == 3000


def test_impossible_unique_raises():
    schema = make(
        [
            {
                "name": "t",
                "rows": 10,
                "columns": [
                    {"name": "x", "type": "enum", "unique": True, "params": {"values": ["a", "b"]}}
                ],
            }
        ]
    )
    with pytest.raises(UniquenessError):
        generate(schema)


def test_validate_detects_orphans_and_cardinality_breaks():
    schema = parent_child(parents=10, children=30, lo=1, hi=5)
    data = generate(schema, seed=1)
    assert validate_data(schema, data) == []
    data["c"].columns["p_id"][0] = 999_999
    problems = validate_data(schema, data)
    assert any("orphan" in p for p in problems)


def test_table_rows_and_head():
    data = generate(parent_child(), seed=1)
    rows = list(data["p"].rows())
    assert len(rows) == 10 and set(rows[0]) == {"id"}
    assert len(data["c"].head(3)) == 3


def test_cardinality_issues_point_at_the_relationship_and_suggest_a_fix():
    from testdatacraft.engine import cardinality_issues

    too_few = parent_child(parents=10, children=5, lo=1, hi=10)
    [issue] = cardinality_issues(too_few)
    assert issue.relationship == 0 and issue.fix == {"min_children": 0}
    assert "need >= 10" in issue.message and "remove the relationship" in issue.message

    too_many = parent_child(parents=10, children=100, lo=0, hi=5)
    [issue] = cardinality_issues(too_many)
    assert issue.fix == {"max_children": 10} and "raise max children" in issue.message

    assert cardinality_issues(parent_child()) == []


def test_fix_cardinality_makes_the_schema_generate():
    from testdatacraft.engine import fix_cardinality

    schema = load_schema(EXAMPLES / "ecommerce.yaml")
    data = schema.model_dump()
    data["tables"][0]["rows"] = 20  # fewer customers than 800 orders can fit at max 8 each
    squeezed = type(schema).model_validate(data)
    assert check_feasibility(squeezed)  # the error the user ran into

    fixed, notes = fix_cardinality(squeezed)
    assert check_feasibility(fixed) == []
    assert fixed.relationships[0].max_children == 40
    assert notes == ["customers -> orders: max_children raised to 40"]
    assert squeezed.relationships[0].max_children == 8  # original untouched
    assert validate_data(fixed, generate(fixed, seed=1)) == []


def test_fix_cardinality_lowers_a_minimum_when_children_shrink():
    from testdatacraft.engine import fix_cardinality

    fixed, notes = fix_cardinality(parent_child(parents=10, children=25, lo=3, hi=10))
    assert fixed.relationships[0].min_children == 2
    assert notes == ["p -> c: min_children lowered to 2"]


def test_a_relationship_can_simply_be_removed():
    schema = parent_child(parents=10, children=5, lo=1, hi=10)
    assert check_feasibility(schema)
    data = schema.model_dump()
    data["relationships"] = []  # the foreign key column becomes an ordinary column
    independent = type(schema).model_validate(data)
    assert check_feasibility(independent) == []
    assert generate(independent, seed=1)["c"].n_rows == 5


def test_a_table_can_be_dropped_with_its_relationships():
    schema = load_schema(EXAMPLES / "ecommerce.yaml")
    data = schema.model_dump()
    data["tables"] = [t for t in data["tables"] if t["name"] != "order_items"]
    data["relationships"] = [
        r for r in data["relationships"] if "order_items" not in (r["parent_table"], r["child_table"])
    ]
    smaller = type(schema).model_validate(data)
    assert [t.name for t in generate(smaller, seed=1).values()] == ["customers", "products", "orders"]
