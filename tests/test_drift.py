import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from testdatacraft.drift import (
    ALL_OPS,
    export_drift,
    parse_ops,
    plan_drift,
    run_drift,
)
from testdatacraft.layers import protected_columns
from testdatacraft.schema import load_schema

EXAMPLES = Path(__file__).parent.parent / "examples"


@pytest.fixture(scope="module")
def schema():
    return load_schema(EXAMPLES / "ecommerce.yaml")


@pytest.fixture(scope="module")
def batches(schema):
    return run_drift(schema, batches=6, seed=42, ops_per_batch=3)


def test_batch_one_is_the_unchanged_baseline(schema, batches):
    first = batches[0]
    assert first.changes == []
    for table in schema.tables:
        assert [c.name for c in first.schema[table.name]] == [c.name for c in table.columns]
        assert list(first.data[table.name].columns) == [c.name for c in table.columns]


def test_data_columns_match_schema_in_every_batch(batches):
    for batch in batches:
        for table, specs in batch.schema.items():
            assert list(batch.data[table].columns) == [c.name for c in specs]
            lengths = {len(v) for v in batch.data[table].columns.values()}
            assert len(lengths) == 1


def test_each_later_batch_has_the_requested_number_of_changes(batches):
    assert [len(b.changes) for b in batches[1:]] == [3] * 5


def test_keys_are_never_touched(schema, batches):
    protected = protected_columns(schema)
    for batch in batches:
        for change in batch.changes:
            if change["op"] in {"drop_column", "rename_column", "change_type"}:
                assert (change["table"], change["column"]) not in protected
        for table, col in protected:
            assert col in batch.data[table].columns


def test_foreign_keys_stay_valid_in_every_batch(schema, batches):
    for batch in batches:
        for rel in schema.relationships:
            parents = set(batch.data[rel.parent_table].columns[rel.parent_column])
            children = batch.data[rel.child_table].columns[rel.child_column]
            assert set(children) <= parents


def test_changes_are_cumulative(batches):
    seen = set()
    for batch in batches:
        for change in batch.changes:
            if change["op"] == "rename_column":
                seen.add((change["table"], change["new_name"]))
    assert seen  # fixture seed produces at least one rename
    last = batches[-1]
    for table, new_name in seen:
        # still present, or later renamed / dropped
        later = [c for b in batches for c in b.changes
                 if c["table"] == table and c.get("column") == new_name
                 and c["op"] in {"rename_column", "drop_column"}]
        assert new_name in last.data[table].columns or later


def test_deterministic(schema):
    a = run_drift(schema, batches=4, seed=7)
    b = run_drift(schema, batches=4, seed=7)
    c = run_drift(schema, batches=4, seed=8)
    assert [x.changes for x in a] == [x.changes for x in b]
    same = all(
        x.data[t].columns == y.data[t].columns for x, y in zip(a, b, strict=True) for t in x.data
    )
    assert same
    assert [x.changes for x in a] != [x.changes for x in c]


def test_batches_contain_different_rows(batches):
    ids = [b.data["customers"].columns["customer_id"] for b in batches[:2]]
    assert ids[0] != ids[1]


def test_single_batch_has_no_drift(schema):
    only = run_drift(schema, batches=1, seed=1)
    assert len(only) == 1 and only[0].changes == []


def test_ops_filter(schema):
    result = run_drift(schema, batches=5, seed=3, ops_per_batch=3, enabled=("add_column",))
    ops = {c["op"] for b in result for c in b.changes}
    assert ops == {"add_column"}
    widths_before = len(result[0].data["customers"].columns)
    total_added = sum(1 for b in result for c in b.changes if c["table"] == "customers")
    assert len(result[-1].data["customers"].columns) == widths_before + total_added


def test_each_operation_kind_works_on_its_own(schema):
    for op in ALL_OPS:
        result = run_drift(schema, batches=4, seed=5, ops_per_batch=2, enabled=(op,))
        kinds = {c["op"] for b in result for c in b.changes}
        assert kinds <= {op}
        for batch in result:
            for table, specs in batch.schema.items():
                assert list(batch.data[table].columns) == [c.name for c in specs]


EXPECTED_PY_TYPES = {
    "string": {str},
    "uuid": {str},
    "enum": {str},
    "int": {int},
    "decimal": {Decimal, float},
    "bool": {bool},
    "date": {date},
    "datetime": {datetime},
}


def test_schema_types_match_the_actual_values(schema):
    """Whatever drift does, the schema snapshot must tell the truth about the data."""
    for seed in (1, 2, 3):
        for batch in run_drift(schema, batches=6, seed=seed, ops_per_batch=3):
            for table, specs in batch.schema.items():
                for spec in specs:
                    values = batch.data[table].columns[spec.name]
                    assert {type(v) for v in values} <= EXPECTED_PY_TYPES[spec.type.value], (
                        batch.name, table, spec.name, spec.type
                    )


def test_type_changes_actually_happen(schema):
    result = run_drift(schema, batches=6, seed=2, ops_per_batch=4, enabled=("change_type",))
    changes = [c for b in result for c in b.changes]
    assert changes and all(c["from_type"] != c["to_type"] for c in changes)


def test_reorder_keeps_the_same_columns(schema):
    result = run_drift(schema, batches=3, seed=4, ops_per_batch=2, enabled=("reorder_columns",))
    for batch in result:
        for table in schema.tables:
            assert sorted(batch.data[table.name].columns) == sorted(c.name for c in table.columns)
    assert any(
        list(result[-1].data[t.name].columns) != [c.name for c in t.columns] for t in schema.tables
    )


def test_plan_validation(schema):
    with pytest.raises(ValueError):
        plan_drift(schema, batches=0)
    with pytest.raises(ValueError):
        plan_drift(schema, batches=2, ops_per_batch=-1)
    with pytest.raises(ValueError):
        plan_drift(schema, batches=2, enabled=("explode",))


def test_parse_ops():
    assert parse_ops("all") == ALL_OPS
    assert parse_ops("add, rename") == ("add_column", "rename_column")
    assert parse_ops("type,type") == ("change_type",)
    with pytest.raises(ValueError):
        parse_ops("add,boom")


def test_export_writes_batches_and_manifest(tmp_path, batches):
    result = export_drift(batches, tmp_path, "csv", seed=42)
    for batch in batches:
        assert (tmp_path / batch.name / "orders.csv").exists()
    manifest = json.loads((tmp_path / "drift_manifest.json").read_text(encoding="utf-8"))
    assert manifest["seed"] == 42 and len(manifest["batches"]) == len(batches)
    for entry, batch in zip(manifest["batches"], batches, strict=True):
        assert entry["changes"] == batch.changes
        for table, cols in entry["schema"].items():
            assert [c["name"] for c in cols] == list(batch.data[table].columns)
        header = (tmp_path / entry["directory"] / "customers.csv").read_text(
            encoding="utf-8"
        ).splitlines()[0]
        assert header.split(",") == [c["name"] for c in entry["schema"]["customers"]]
    assert result.paths[-1].name == "drift_manifest.json"
