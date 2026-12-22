import json
from collections import Counter
from pathlib import Path

import pytest
from pydantic import ValidationError

from testdatacraft.engine import generate, validate_data
from testdatacraft.layers import protected_columns
from testdatacraft.quality import QualityConfig, apply_quality, profile_data
from testdatacraft.schema import load_schema, load_schema_from_dict

EXAMPLES = Path(__file__).parent.parent / "examples"


@pytest.fixture(scope="module")
def schema():
    return load_schema(EXAMPLES / "ecommerce.yaml")


@pytest.fixture(scope="module")
def clean(schema):
    return generate(schema, seed=42)


def cols_of(data):
    return {t: {c: list(v) for c, v in gt.columns.items()} for t, gt in data.items()}


def test_clean_mode_changes_nothing(schema, clean):
    out, manifest = apply_quality(schema, clean, "clean", seed=42)
    assert cols_of(out) == cols_of(clean)
    assert manifest.events == [] and manifest.duplicates == []
    assert all(v["rows_clean"] == v["rows_final"] for v in manifest.summary().values())


def test_input_is_not_mutated(schema, clean):
    before = cols_of(clean)
    apply_quality(schema, clean, "mixed", seed=1)
    assert cols_of(clean) == before


def test_realistic_only_declared_nulls(schema, clean):
    out, manifest = apply_quality(schema, clean, "realistic", seed=42)
    assert {(e.table, e.column, e.layer) for e in manifest.events} == {
        ("customers", "phone", "null")
    }
    assert manifest.count(table="customers", column="phone") == 10  # 5% of 200
    assert out["customers"].n_rows == 200


def test_mixed_manifest_matches_data(schema, clean):
    out, manifest = apply_quality(schema, clean, "mixed", seed=42)
    for table, gt in out.items():
        n = clean[table].n_rows  # duplicates are appended after the original rows
        for col, values in gt.columns.items():
            nulls_in_original_rows = sum(1 for v in values[:n] if v is None)
            assert nulls_in_original_rows == manifest.count(table=table, column=col, layer="null")


def test_mixed_produces_mixed_types(schema, clean):
    out, _ = apply_quality(schema, clean, "mixed", seed=42)
    qty_types = profile_data(out)["order_items"]["quantity"]["types"]
    assert "int" in qty_types and "str" in qty_types


def test_keys_are_protected(schema, clean):
    out, _ = apply_quality(schema, clean, "mixed", seed=42)
    for table, col in protected_columns(schema):
        n = clean[table].n_rows
        assert out[table].columns[col][:n] == clean[table].columns[col]


def test_no_orphans_even_when_dirty(schema, clean):
    out, _ = apply_quality(schema, clean, "mixed", seed=7)
    problems = validate_data(schema, out)
    assert not any("orphan" in p for p in problems)


def test_duplicates_are_exact_copies(schema, clean):
    out, manifest = apply_quality(schema, clean, "mixed", seed=42)
    assert out["order_items"].n_rows == 2400 + 24  # 1% of 2400
    rows = list(out["order_items"].rows())
    dups = [d for d in manifest.duplicates if d["table"] == "order_items"]
    assert len(dups) == 24
    for d in dups:
        assert rows[d["row"]] == rows[d["source_row"]]
    assert manifest.summary()["order_items"]["duplicate_rows"] == 24


def test_outliers_are_out_of_range(schema, clean):
    out, manifest = apply_quality(schema, clean, "mixed", seed=42)
    events = [e for e in manifest.events if e.layer == "outlier" and e.column == "price"]
    assert events
    for e in events:
        assert e.value > 9999 or e.value < 0


def test_dirty_values_differ_from_original(schema, clean):
    _, manifest = apply_quality(schema, clean, "mixed", seed=42)
    dirty = [e for e in manifest.events if e.layer == "dirty"]
    assert dirty and all(e.value != e.original for e in dirty)


def test_no_cell_touched_twice(schema, clean):
    _, manifest = apply_quality(schema, clean, "mixed", seed=42)
    keys = [(e.table, e.row, e.column) for e in manifest.events]
    assert len(keys) == len(set(keys))


def test_required_nulls_are_flagged(schema, clean):
    _, manifest = apply_quality(schema, clean, "mixed", seed=42)
    kinds = {e.kind for e in manifest.events if e.layer == "null"}
    assert kinds == {"null", "null_in_required"}
    assert all(e.column != "customer_id" for e in manifest.events if e.table == "orders")


def test_tiny_percentages_still_affect_one_row(schema, clean):
    cfg = QualityConfig(mode="custom", outlier_pct=0.1)
    _, manifest = apply_quality(schema, clean, cfg, seed=1)
    assert manifest.count(table="products", column="price", layer="outlier") == 1


def test_deterministic(schema, clean):
    a, ma = apply_quality(schema, clean, "mixed", seed=5)
    b, mb = apply_quality(schema, clean, "mixed", seed=5)
    c, mc = apply_quality(schema, clean, "mixed", seed=6)
    assert cols_of(a) == cols_of(b) and ma.events == mb.events
    assert ma.events != mc.events


def test_schema_declared_dirty_pct_honoured():
    schema = load_schema_from_dict(
        {
            "name": "s",
            "tables": [
                {
                    "name": "t",
                    "rows": 100,
                    "columns": [
                        {"name": "id", "type": "int", "primary_key": True},
                        {"name": "city", "type": "string", "generator": "city", "dirty_pct": 40},
                        {"name": "name", "type": "string", "generator": "person_name"},
                    ],
                }
            ],
        }
    )
    data = generate(schema, seed=1)
    cfg = QualityConfig(mode="mixed", dirty=True)  # default_dirty_pct stays 0
    _, manifest = apply_quality(schema, data, cfg, seed=1)
    assert manifest.count(column="city", layer="dirty") == 40
    assert manifest.count(column="name") == 0


def test_custom_config(schema, clean):
    cfg = QualityConfig(mode="custom", dirty=True, default_dirty_pct=50)
    _, manifest = apply_quality(schema, clean, cfg, seed=1)
    assert manifest.count(table="customers", column="city", layer="dirty") == 100
    assert manifest.count(layer="null") == 0 and manifest.duplicates == []


def test_custom_preset_needs_explicit_config():
    with pytest.raises(ValueError):
        QualityConfig.preset("custom")


def test_percentages_validated():
    with pytest.raises(ValidationError):
        QualityConfig(default_dirty_pct=101)


def test_manifest_json(schema, clean, tmp_path):
    _, manifest = apply_quality(schema, clean, "mixed", seed=42)
    path = tmp_path / "manifest.json"
    manifest.to_json(path)
    loaded = json.loads(path.read_text(encoding="utf-8"))
    assert loaded["seed"] == 42 and loaded["mode"] == "mixed"
    assert len(loaded["events"]) == len(manifest.events)
    assert "events" not in json.loads(manifest.to_json(include_events=False))


def test_summary_counts_add_up(schema, clean):
    _, manifest = apply_quality(schema, clean, "mixed", seed=42)
    total = sum(
        sum(layers.values())
        for t in manifest.summary().values()
        for layers in t["columns"].values()
    )
    assert total == len(manifest.events)
    assert Counter(e.layer for e in manifest.events).keys() <= {"null", "dirty", "outlier"}
