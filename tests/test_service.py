import io
import json
import zipfile

import pytest

from testdatacraft import service, templates
from testdatacraft.engine import GeneratedTable
from testdatacraft.exporters import ExportOptions

NAMES = templates.available()


def zip_names(payload: bytes) -> set[str]:
    return set(zipfile.ZipFile(io.BytesIO(payload)).namelist())


def row(**kw):
    base = {"name": "c", "type": "string", "generator": "", "params": "", "primary_key": False,
            "unique": False, "nullable": False, "null_pct": 0, "dirty_pct": 0}
    return {**base, **kw}


@pytest.mark.parametrize("name", NAMES)
def test_editor_roundtrip_keeps_every_template_column(name):
    schema = templates.load_template(name)
    for table in schema.tables:
        rows = service.table_to_editor_rows(table)
        assert service.editor_rows_to_columns(rows) == table.columns


def test_editor_rows_defaults_and_blank_values():
    nan = float("nan")
    cols = service.editor_rows_to_columns(
        [row(name=" city ", type="string", generator=None, params=nan, null_pct=nan,
             primary_key=None, nullable=None)]
    )
    assert cols[0].name == "city" and cols[0].generator is None and cols[0].params == {}
    assert cols[0].null_pct == 0 and cols[0].primary_key is False


@pytest.mark.parametrize(
    "bad,message",
    [
        (row(name=""), "name is required"),
        (row(type="text"), "type must be one of"),
        (row(generator="nope"), "unknown generator 'nope'"),
        (row(params="{bad"), "valid JSON"),
        (row(params="[1, 2]"), "JSON object"),
        (row(null_pct=10), "nullable"),
        (row(null_pct=150, nullable=True), "100"),
    ],
)
def test_editor_row_errors_are_readable(bad, message):
    with pytest.raises(ValueError, match=message):
        service.editor_rows_to_columns([bad])


def test_edited_table_replaces_rows_and_columns():
    schema = templates.load_template("hospital")
    table = schema.table("doctors")
    columns = [c for c in table.columns if c.name != "phone"]
    edited = service.with_edited_table(schema, "doctors", 7, columns)
    assert edited.table("doctors").rows == 7
    assert not edited.table("doctors").has_column("phone")
    assert schema.table("doctors").has_column("phone")  # original untouched


def test_removing_a_linked_column_is_rejected():
    schema = templates.load_template("hospital")
    columns = [c for c in schema.table("appointments").columns if c.name != "patient_id"]
    with pytest.raises(ValueError, match="appointments"):
        service.with_edited_table(schema, "appointments", 10, columns)


def test_check_schema():
    schema = templates.load_template("banking")
    assert service.check_schema(schema) is None

    bad_enum = service.with_edited_table(
        schema, "loans", 80,
        [c if c.name != "status" else c.model_copy(update={"params": {}})
         for c in schema.table("loans").columns],
    )
    assert "enum needs params.values" in service.check_schema(bad_enum)

    too_few = service.with_edited_table(schema, "accounts", 5, schema.table("accounts").columns)
    assert "need" in service.check_schema(too_few)


def test_run_generation_with_profile_and_overrides():
    schema = templates.load_template("education")
    result = service.run_generation(schema, profile="pipeline_testing", seed=3)
    assert result.settings.mode == "mixed" and result.manifest.events
    clean = service.run_generation(schema, profile="pipeline_testing", mode="clean", scale=2)
    assert clean.data["students"].n_rows == 500 and clean.manifest.events == []
    with pytest.raises(ValueError):
        service.run_generation(schema, profile="nope")


def test_build_zip_contents():
    schema = templates.load_template("hospital")
    result = service.run_generation(schema, profile="pipeline_testing")
    payload, warnings = service.build_zip(result, "csv")
    assert zip_names(payload) == {"patients.csv", "doctors.csv", "appointments.csv",
                                  "billing.csv", "manifest.json"}
    assert warnings == []
    no_manifest = service.run_generation(schema, profile="demo")
    assert "manifest.json" not in zip_names(service.build_zip(no_manifest, "jsonl")[0])


def test_build_zip_passes_csv_options():
    result = service.run_generation(templates.load_template("hr"), profile="demo")
    payload, _ = service.build_zip(result, "csv", ExportOptions(delimiter="|", null_repr="NULL"))
    text = zipfile.ZipFile(io.BytesIO(payload)).read("departments.csv").decode("utf-8")
    assert text.splitlines()[0] == "department_id|department_name|location"


def test_build_zip_parquet_warning():
    pytest.importorskip("pyarrow")
    result = service.run_generation(templates.load_template("hospital"), profile="pipeline_testing")
    payload, warnings = service.build_zip(result, "parquet")
    assert "patients.parquet" in zip_names(payload) and warnings


def test_build_drift_zip():
    schema = templates.load_template("logistics")
    payload, _ = service.build_drift_zip(
        schema, batches=3, ops_per_batch=2, enabled=("add_column", "rename_column"), seed=1,
        fmt="csv",
    )
    names = zip_names(payload)
    assert "drift_manifest.json" in names and "batch_003/shipments.csv" in names
    manifest = json.loads(zipfile.ZipFile(io.BytesIO(payload)).read("drift_manifest.json"))
    assert len(manifest["batches"]) == 3


def test_load_uploaded_schema():
    raw = templates.template_text("hr").encode("utf-8")
    assert service.load_uploaded_schema(raw).name == "hr"
    assert service.load_uploaded_schema(b"\xef\xbb\xbf" + raw).name == "hr"  # Excel style BOM
    with pytest.raises(ValueError):
        service.load_uploaded_schema(b"- just\n- a list\n")
    with pytest.raises(ValueError):
        service.load_uploaded_schema(b"name: x\ntables: []\n")


def test_infer_from_uploads():
    customers = b"customer_id,full_name,city\n1,Asha,Madurai\n2,Ravi,Chennai\n3,Meena,Salem\n"
    orders = b"order_id,customer_id,total_amount\n10,1,250.5\n11,1,99.0\n12,3,410.25\n"
    schema = service.infer_from_uploads([("customers.csv", customers), ("orders.csv", orders)])
    assert [t.name for t in schema.tables] == ["customers", "orders"]
    assert [(r.parent_table, r.child_table) for r in schema.relationships] == [
        ("customers", "orders")
    ]
    with pytest.raises(ValueError, match="at least one"):
        service.infer_from_uploads([])


def test_display_columns_makes_mixed_types_safe():
    table = GeneratedTable("t", {"a": [1, "x", None], "b": [1, 2, 3], "c": ["p", "q", None]})
    shown = service.display_columns(table, 2)
    assert shown["a"] == ["1", "x"] and shown["b"] == [1, 2] and shown["c"] == ["p", "q"]


def test_formats_and_totals():
    assert {"csv", "json", "jsonl"} <= set(service.available_formats())
    assert service.total_rows(templates.load_template("hr")) == 8 + 150 + 3000 + 900
