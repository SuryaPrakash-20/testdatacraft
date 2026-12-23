from pathlib import Path

import pytest
import yaml

from testdatacraft import templates
from testdatacraft.engine import check_feasibility, generate, validate_data
from testdatacraft.exporters import export_dataset
from testdatacraft.generators import generate_column
from testdatacraft.infer import (
    guess_from_name,
    guess_from_values,
    infer_from_columns,
    infer_from_csvs,
    infer_schema,
    normalize,
    parse_table_spec,
    read_csv_sample,
    schema_to_yaml,
)
from testdatacraft.quality import apply_quality
from testdatacraft.schema import ColumnSpec, ColumnType, load_schema_from_dict


@pytest.mark.parametrize(
    "name,type_,generator",
    [
        ("email", "string", "email"),
        ("Email Address", "string", "email"),
        ("phone_number", "string", "phone_in"),
        ("mobile", "string", "phone_in"),
        ("pincode", "string", "pincode"),
        ("customerName", "string", "person_name"),
        ("full_name", "string", "person_name"),
        ("name", "string", "person_name"),
        ("product_name", "string", "word"),
        ("restaurant_name", "string", "company"),
        ("city", "string", "city"),
        ("billing_address", "string", "address"),
        ("upi_id", "string", "upi_id"),
        ("ifsc_code", "string", "ifsc_code"),
        ("notes", "string", "sentence"),
        ("order_status", "enum", None),
        ("payment_method", "enum", None),
        ("is_active", "bool", None),
        ("created_at", "datetime", None),
        ("order_date", "date", None),
        ("date_of_birth", "date", None),
        ("total_amount", "decimal", None),
        ("salary", "decimal", None),
        ("quantity", "int", None),
        ("age", "int", None),
        ("customer_id", "uuid", None),
        ("something_odd", "string", "word"),
    ],
)
def test_name_rules(name, type_, generator):
    guess = guess_from_name(name)
    assert guess["type"].value == type_ and guess["generator"] == generator


def test_normalize():
    assert normalize("CustomerName") == "customer_name"
    assert normalize("Customer Name") == "customer_name"
    assert normalize("customer-name") == "customer_name"


def test_every_guess_can_actually_generate():
    for name in ["email", "phone", "pincode", "full_name", "city", "address", "company_name",
                 "job_title", "upi_id", "pan_number", "ifsc_code", "account_number",
                 "vehicle_number", "website", "notes", "order_status", "is_verified",
                 "created_at", "order_date", "price", "quantity", "customer_id", "zzz"]:
        guess = guess_from_name(name)
        col = ColumnSpec(name=name, type=guess["type"], generator=guess["generator"],
                         params=guess["params"])
        assert len(generate_column(col, 5, seed=1)) == 5, name


def test_value_detection_numbers_and_ranges():
    guess, nullable, pct = guess_from_values("x", ["5", "9", "", "7", ""])
    assert guess["type"] == ColumnType.INT and guess["params"] == {"min": 5, "max": 9}
    assert nullable and pct == 40.0
    guess, *_ = guess_from_values("x", ["1.5", "2", "10.25"])
    assert guess["type"] == ColumnType.DECIMAL
    assert guess["params"] == {"min": 1.5, "max": 10.25, "places": 2}


def test_value_detection_other_types():
    assert guess_from_values("x", ["true", "false", "true"])[0]["type"] == ColumnType.BOOL
    assert guess_from_values("x", ["yes", "no"])[0]["type"] == ColumnType.BOOL
    uid = "5ef1a110-3fd0-4232-8b14-fdb27d0aef6a"
    assert guess_from_values("x", [uid, uid])[0]["type"] == ColumnType.UUID
    guess, *_ = guess_from_values("x", ["2026-03-01", "2026-01-15"])
    assert guess["type"] == ColumnType.DATE
    assert guess["params"] == {"start": "2026-01-15", "end": "2026-03-01"}
    guess, *_ = guess_from_values("x", ["2026-03-01T10:00:00", "2026-01-15 08:30:00"])
    assert guess["type"] == ColumnType.DATETIME


def test_leading_zeros_and_phone_numbers_stay_text():
    assert guess_from_values("code", ["007", "010"])[0]["type"] == ColumnType.STRING
    guess, *_ = guess_from_values("phone", ["9876543210", "9123456780"])
    assert guess["generator"] == "phone_in"
    guess, *_ = guess_from_values("pincode", ["560001", "600042"])
    assert guess["generator"] == "pincode"


def test_enum_detected_from_repeating_values_with_weights():
    values = ["red"] * 12 + ["blue"] * 6 + ["green"] * 2
    guess, *_ = guess_from_values("colour", values)
    assert guess["type"] == ColumnType.ENUM
    assert guess["params"]["values"] == ["red", "blue", "green"]
    assert guess["params"]["weights"] == [12, 6, 2]


def test_unique_text_is_not_an_enum():
    guess, *_ = guess_from_values("title_x", [f"item {i}" for i in range(30)])
    assert guess["type"] == ColumnType.STRING


def test_email_name_but_values_are_not_emails():
    guess, *_ = guess_from_values("email", ["abc", "def", "ghi", "jkl", "mno", "pqr", "stu"])
    assert guess["generator"] != "email"


def test_names_only_schema_finds_keys_and_relationships():
    schema = infer_from_columns(
        "shop",
        {
            "customers": ["customer_id", "full_name", "email"],
            "orders": ["order_id", "customer_id", "order_date", "total_amount"],
            "order_items": ["item_id", "order_id", "quantity"],
        },
    )
    pk = {t.name: [c.name for c in t.columns if c.primary_key] for t in schema.tables}
    assert pk == {"customers": ["customer_id"], "orders": ["order_id"], "order_items": ["item_id"]}
    links = {(r.parent_table, r.child_table, r.child_column) for r in schema.relationships}
    assert links == {("customers", "orders", "customer_id"), ("orders", "order_items", "order_id")}
    rows = {t.name: t.rows for t in schema.tables}
    assert rows["customers"] < rows["orders"] < rows["order_items"]
    assert check_feasibility(schema) == []
    assert validate_data(schema, generate(schema, seed=1)) == []


def test_bare_id_column_links_to_table_name():
    schema = infer_from_columns(
        "s", {"departments": ["id", "name"], "employees": ["id", "department_id", "name"]}
    )
    assert [(r.parent_table, r.child_table) for r in schema.relationships] == [
        ("departments", "employees")
    ]
    assert validate_data(schema, generate(schema, seed=1)) == []


def test_mutual_links_do_not_create_a_cycle():
    schema = infer_from_columns(
        "s", {"a": ["a_id", "b_id"], "b": ["b_id", "a_id"]}
    )
    assert len(schema.relationships) == 1
    generate(schema, seed=1)  # must not raise


def test_schema_yaml_roundtrip():
    schema = infer_from_columns("shop", {"customers": ["customer_id", "email", "is_active"]})
    again = load_schema_from_dict(yaml.safe_load(schema_to_yaml(schema)))
    assert again == schema


def test_parse_table_spec():
    assert parse_table_spec("orders=order_id, amount") == ("orders", ["order_id", "amount"])
    for bad in ("orders", "=a,b", "orders="):
        with pytest.raises(ValueError):
            parse_table_spec(bad)


def test_infer_from_csv_files_reproduces_a_template(tmp_path):
    original = templates.load_template("hospital")
    data, _ = apply_quality(original, generate(original, seed=3), "realistic", seed=3)
    export_dataset(data, tmp_path, "csv")
    files = sorted(tmp_path.glob("*.csv"))

    inferred = infer_from_csvs("hospital_copy", files)

    assert {t.name: t.rows for t in inferred.tables} == {t.name: t.rows for t in original.tables}
    links = {(r.parent_table, r.child_table, r.child_column) for r in inferred.relationships}
    assert links == {(r.parent_table, r.child_table, r.child_column) for r in original.relationships}
    patients = {c.name: c for c in inferred.table("patients").columns}
    assert patients["patient_id"].primary_key
    assert patients["age"].type == ColumnType.INT
    assert 1 <= patients["age"].params["min"] <= patients["age"].params["max"] <= 95
    assert patients["phone"].generator == "phone_in" and patients["phone"].nullable
    assert patients["blood_group"].type == ColumnType.ENUM
    assert patients["registered_on"].type == ColumnType.DATE
    assert check_feasibility(inferred) == []
    assert validate_data(inferred, generate(inferred, seed=1)) == []


def test_csv_errors(tmp_path):
    empty = tmp_path / "empty.csv"
    empty.write_text("", encoding="utf-8")
    header_only = tmp_path / "h.csv"
    header_only.write_text("a,b\n", encoding="utf-8")
    dupes = tmp_path / "d.csv"
    dupes.write_text("a,a\n1,2\n", encoding="utf-8")
    blank = tmp_path / "b.csv"
    blank.write_text("a,\n1,2\n", encoding="utf-8")
    for path in (empty, header_only, dupes, blank):
        with pytest.raises(ValueError):
            read_csv_sample(path)


def test_two_files_same_table_name(tmp_path):
    (tmp_path / "x").mkdir()
    a = tmp_path / "orders.csv"
    b = tmp_path / "x" / "Orders.csv"
    for f in (a, b):
        f.write_text("order_id\n1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="map to the table name"):
        infer_from_csvs("s", [a, b])


def test_infer_schema_respects_row_count_override():
    schema = infer_schema("s", {"t": {"id": ["1", "2", "3"]}}, row_counts={"t": 50})
    assert schema.table("t").rows == 50


def test_read_csv_sample_counts_rows(tmp_path):
    path = Path(tmp_path) / "t.csv"
    path.write_text("id,name\n1,a\n2,\n3,c\n", encoding="utf-8")
    sample, total = read_csv_sample(path)
    assert total == 3 and sample["name"] == ["a", None, "c"]
