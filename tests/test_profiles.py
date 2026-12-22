from pathlib import Path

import pytest

from testdatacraft.engine import check_feasibility, generate
from testdatacraft.profiles import PROFILES, resolve_settings, scale_schema
from testdatacraft.schema import load_schema, load_schema_from_dict

EXAMPLES = Path(__file__).parent.parent / "examples"


def test_expected_profiles_exist():
    assert {"demo", "functional", "pipeline_testing", "load_testing"} <= set(PROFILES)


def test_no_profile_gives_old_defaults():
    s = resolve_settings()
    assert (s.mode, s.fmt, s.manifest, s.scale) == ("clean", "csv", True, 1.0)


def test_profile_values():
    s = resolve_settings("pipeline_testing")
    assert s.mode == "mixed" and s.manifest is True
    s = resolve_settings("demo")
    assert s.mode == "clean" and s.manifest is False
    s = resolve_settings("load_testing")
    assert s.scale == 100 and s.fmt == "parquet" and not s.fmt_from_user


def test_explicit_values_override_profile():
    s = resolve_settings("pipeline_testing", mode="clean", fmt="json", manifest=False, scale=2)
    assert (s.mode, s.fmt, s.manifest, s.scale, s.fmt_from_user) == ("clean", "json", False, 2, True)


def test_unknown_profile():
    with pytest.raises(ValueError, match="available"):
        resolve_settings("nope")


@pytest.mark.parametrize("name", ["ecommerce", "food_delivery"])
@pytest.mark.parametrize("factor", [0.1, 0.33, 0.5, 2, 3.7, 10, 100])
def test_scaled_schema_stays_feasible(name, factor):
    scaled = scale_schema(load_schema(EXAMPLES / f"{name}.yaml"), factor)
    assert check_feasibility(scaled) == []
    assert all(t.rows >= 1 for t in scaled.tables)


def test_scale_changes_rows_and_not_the_original():
    schema = load_schema(EXAMPLES / "ecommerce.yaml")
    scaled = scale_schema(schema, 2)
    assert schema.table("customers").rows == 200
    assert scaled.table("customers").rows == 400
    assert scaled.table("orders").rows == 1600


def test_scale_one_is_identity():
    schema = load_schema(EXAMPLES / "ecommerce.yaml")
    assert scale_schema(schema, 1) is schema


def test_scale_must_be_positive():
    with pytest.raises(ValueError):
        scale_schema(load_schema(EXAMPLES / "ecommerce.yaml"), 0)


def test_scaled_data_generates():
    scaled = scale_schema(load_schema(EXAMPLES / "ecommerce.yaml"), 0.33)
    data = generate(scaled, seed=1)
    assert {t.name: data[t.name].n_rows for t in scaled.tables} == {t.name: t.rows for t in scaled.tables}


def test_impossible_scaling_is_reported():
    schema = load_schema_from_dict(
        {
            "name": "s",
            "tables": [
                {"name": "a", "rows": 10, "columns": [{"name": "id", "type": "int", "primary_key": True}]},
                {"name": "b", "rows": 10, "columns": [{"name": "id", "type": "int", "primary_key": True}]},
                {"name": "c", "rows": 100, "columns": [{"name": "a_id", "type": "int"}, {"name": "b_id", "type": "int"}]},
            ],
            "relationships": [
                {"parent_table": "a", "parent_column": "id", "child_table": "c", "child_column": "a_id",
                 "min_children": 10, "max_children": 10},
                {"parent_table": "b", "parent_column": "id", "child_table": "c", "child_column": "b_id",
                 "min_children": 5, "max_children": 5},
            ],
        }
    )
    with pytest.raises(ValueError, match="cannot scale"):
        scale_schema(schema, 2)
