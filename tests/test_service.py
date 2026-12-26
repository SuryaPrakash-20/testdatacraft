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


def edited(schema, table_name, **changes):
    data = schema.model_dump()
    for table in data["tables"]:
        if table["name"] == table_name:
            table.update(changes)
    return type(schema).model_validate(data)


def test_check_schema():
    schema = templates.load_template("banking")
    assert service.check_schema(schema) is None

    loans = schema.table("loans").model_dump()
    for col in loans["columns"]:
        if col["name"] == "status":
            col["params"] = {}  # enum without values
    bad_enum = edited(schema, "loans", columns=loans["columns"])
    assert "enum needs params.values" in service.check_schema(bad_enum)

    too_few = edited(schema, "accounts", rows=5)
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
