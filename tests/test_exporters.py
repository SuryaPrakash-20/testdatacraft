import csv
import json
from datetime import date
from decimal import Decimal

import pytest

from testdatacraft.engine import GeneratedTable, generate
from testdatacraft.exporters import (
    ExportOptions,
    ExporterUnavailableError,
    UnknownFormatError,
    export_dataset,
    get_exporter,
)
from testdatacraft.quality import apply_quality
from testdatacraft.schema import load_schema

from pathlib import Path

EXAMPLES = Path(__file__).parent.parent / "examples"


@pytest.fixture(scope="module")
def schema():
    return load_schema(EXAMPLES / "ecommerce.yaml")


@pytest.fixture(scope="module")
def clean(schema):
    return generate(schema, seed=42)


def small_table():
    return {
        "t": GeneratedTable(
            "t",
            {
                "id": [1, 2, 3],
                "name": ["a", None, "c;d"],
                "price": [Decimal("10.50"), Decimal("3.00"), None],
                "day": [date(2026, 1, 2), None, date(2026, 3, 4)],
                "ok": [True, False, None],
            },
        )
    }


def read_csv(path, **kw):
    with open(path, newline="", encoding=kw.pop("encoding", "utf-8")) as fh:
        return list(csv.reader(fh, **kw))


def test_csv_content(tmp_path):
    export_dataset(small_table(), tmp_path, "csv")
    rows = read_csv(tmp_path / "t.csv")
    assert rows[0] == ["id", "name", "price", "day", "ok"]
    assert rows[1] == ["1", "a", "10.50", "2026-01-02", "true"]
    assert rows[2] == ["2", "", "3.00", "", "false"]
    assert rows[3] == ["3", "c;d", "", "2026-03-04", ""]


def test_csv_options(tmp_path):
    opts = ExportOptions(delimiter="|", null_repr="NULL", header=False, encoding="utf-8-sig")
    export_dataset(small_table(), tmp_path, "csv", opts)
    raw = (tmp_path / "t.csv").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    rows = read_csv(tmp_path / "t.csv", delimiter="|", encoding="utf-8-sig")
    assert len(rows) == 3 and rows[1][1] == "NULL"


def test_csv_bad_delimiter(tmp_path):
    with pytest.raises(ValueError):
        export_dataset(small_table(), tmp_path, "csv", ExportOptions(delimiter="||"))


def test_json_and_jsonl(tmp_path):
    export_dataset(small_table(), tmp_path, "json")
    export_dataset(small_table(), tmp_path, "jsonl")
    records = json.loads((tmp_path / "t.json").read_text(encoding="utf-8"))
    assert len(records) == 3
    assert records[0] == {
        "id": 1, "name": "a", "price": "10.50", "day": "2026-01-02", "ok": True,
    }
    assert records[1]["name"] is None
    lines = (tmp_path / "t.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line) for line in lines] == records


def test_one_file_per_table_plus_manifest(tmp_path, schema, clean):
    data, manifest = apply_quality(schema, clean, "mixed", seed=42)
    result = export_dataset(data, tmp_path, "csv", manifest=manifest)
    names = sorted(p.name for p in result.paths)
    assert names == sorted([f"{t.name}.csv" for t in schema.tables] + ["manifest.json"])
    assert all((tmp_path / n).exists() for n in names)
    for t in schema.tables:
        rows = read_csv(tmp_path / f"{t.name}.csv")
        assert len(rows) - 1 == data[t.name].n_rows  # minus header


def test_output_folder_is_created(tmp_path, clean):
    target = tmp_path / "a" / "b"
    export_dataset(clean, target, "jsonl")
    assert (target / "customers.jsonl").exists()


def test_unknown_format(tmp_path, clean):
    with pytest.raises(UnknownFormatError):
        export_dataset(clean, tmp_path, "xml")
    with pytest.raises(UnknownFormatError):
        get_exporter("nope")


def test_parquet_roundtrip(tmp_path, schema, clean):
    pq = pytest.importorskip("pyarrow.parquet")
    export_dataset(clean, tmp_path, "parquet")
    for t in schema.tables:
        assert pq.read_table(tmp_path / f"{t.name}.parquet").num_rows == t.rows


def test_parquet_mixed_types_become_strings(tmp_path, schema, clean):
    pq = pytest.importorskip("pyarrow.parquet")
    data, _ = apply_quality(schema, clean, "mixed", seed=42)
    result = export_dataset(data, tmp_path, "parquet")
    assert any("order_items.quantity" in w for w in result.warnings)
    table = pq.read_table(tmp_path / "order_items.parquet")
    assert str(table.schema.field("quantity").type) == "string"
    assert table.num_rows == data["order_items"].n_rows


def test_parquet_without_pyarrow(tmp_path, monkeypatch, clean):
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name.startswith("pyarrow"):
            raise ImportError("no pyarrow")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(ExporterUnavailableError):
        export_dataset(clean, tmp_path, "parquet")
