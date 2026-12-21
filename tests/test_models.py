from pathlib import Path

import pytest
from pydantic import ValidationError

from testdatacraft.schema import (
    ColumnSpec,
    ColumnType,
    Relationship,
    SchemaSpec,
    TableSpec,
    load_schema,
    load_schema_from_dict,
)

EXAMPLE = Path(__file__).parent.parent / "examples" / "food_delivery.yaml"


def col(name: str, **kw) -> dict:
    return {"name": name, "type": "string", **kw}


def schema_dict() -> dict:
    return {
        "name": "s",
        "tables": [
            {"name": "a", "rows": 10, "columns": [col("id")]},
            {"name": "b", "rows": 20, "columns": [col("id"), col("a_id")]},
        ],
        "relationships": [
            {
                "parent_table": "a",
                "parent_column": "id",
                "child_table": "b",
                "child_column": "a_id",
            }
        ],
    }


def test_example_schema_loads():
    schema = load_schema(EXAMPLE)
    assert [t.name for t in schema.tables] == ["customers", "orders"]
    assert schema.table("orders").column("order_amount").type == ColumnType.DECIMAL


def test_valid_schema_dict():
    schema = load_schema_from_dict(schema_dict())
    assert len(schema.relationships) == 1


def test_single_table_schema_is_valid():
    schema = SchemaSpec(name="s", tables=[TableSpec(name="t", rows=5, columns=[ColumnSpec(name="x", type="int")])])
    assert schema.relationships == []


def test_null_pct_requires_nullable():
    with pytest.raises(ValidationError):
        ColumnSpec(name="x", type="string", null_pct=10)


def test_primary_key_cannot_be_nullable():
    with pytest.raises(ValidationError):
        ColumnSpec(name="x", type="uuid", primary_key=True, nullable=True)


@pytest.mark.parametrize("field", ["null_pct", "dirty_pct"])
@pytest.mark.parametrize("value", [-1, 101])
def test_percentages_bounded(field, value):
    with pytest.raises(ValidationError):
        ColumnSpec(name="x", type="string", nullable=True, **{field: value})


def test_duplicate_columns_rejected():
    with pytest.raises(ValidationError):
        TableSpec(name="t", rows=1, columns=[col("x"), col("x")])


def test_rows_must_be_positive():
    with pytest.raises(ValidationError):
        TableSpec(name="t", rows=0, columns=[col("x")])


def test_duplicate_tables_rejected():
    data = schema_dict()
    data["tables"].append(data["tables"][0])
    with pytest.raises(ValidationError):
        load_schema_from_dict(data)


def test_relationship_unknown_table():
    data = schema_dict()
    data["relationships"][0]["child_table"] = "nope"
    with pytest.raises(ValidationError):
        load_schema_from_dict(data)


def test_relationship_unknown_column():
    data = schema_dict()
    data["relationships"][0]["child_column"] = "nope"
    with pytest.raises(ValidationError):
        load_schema_from_dict(data)


def test_relationship_range():
    with pytest.raises(ValidationError):
        Relationship(
            parent_table="a",
            parent_column="id",
            child_table="b",
            child_column="a_id",
            min_children=5,
            max_children=1,
        )
