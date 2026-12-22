import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from testdatacraft.cli import app
from testdatacraft.engine import check_feasibility
from testdatacraft.schema import load_schema, load_schema_from_dict

runner = CliRunner()
EXAMPLES = Path(__file__).parent.parent / "examples"
ECOM = str(EXAMPLES / "ecommerce.yaml")


def test_generate_clean_csv(tmp_path):
    result = runner.invoke(app, ["generate", ECOM, "-o", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "customers.csv").exists()
    assert "wrote 5 files" in result.output
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["mode"] == "clean" and manifest["events"] == []


def test_generate_mixed_reports_injections(tmp_path):
    result = runner.invoke(
        app, ["generate", ECOM, "--mode", "mixed", "--format", "jsonl", "--out", str(tmp_path)]
    )
    assert result.exit_code == 0, result.output
    assert "injected:" in result.output
    assert (tmp_path / "orders.jsonl").exists()


def test_generate_same_seed_same_files(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    for out in (a, b):
        assert runner.invoke(
            app, ["generate", ECOM, "-m", "mixed", "-s", "7", "-o", str(out)]
        ).exit_code == 0
    assert (a / "orders.csv").read_bytes() == (b / "orders.csv").read_bytes()
    assert (a / "manifest.json").read_bytes() == (b / "manifest.json").read_bytes()


def test_no_manifest_flag(tmp_path):
    runner.invoke(app, ["generate", ECOM, "--no-manifest", "-o", str(tmp_path)])
    assert not (tmp_path / "manifest.json").exists()


def test_csv_options(tmp_path):
    result = runner.invoke(
        app, ["generate", ECOM, "--delimiter", "|", "--encoding", "utf-8-sig", "-o", str(tmp_path)]
    )
    assert result.exit_code == 0, result.output
    head = (tmp_path / "products.csv").read_bytes()
    assert head.startswith(b"\xef\xbb\xbf") and b"|" in head.split(b"\n")[0]


def test_missing_schema_file(tmp_path):
    result = runner.invoke(app, ["generate", str(tmp_path / "nope.yaml")])
    assert result.exit_code == 2


def test_invalid_schema_content(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("name: x\ntables: []\n", encoding="utf-8")
    result = runner.invoke(app, ["generate", str(bad), "-o", str(tmp_path / "out")])
    assert result.exit_code == 1 and "error:" in result.output


def test_infeasible_row_counts_fail_cleanly(tmp_path):
    schema = tmp_path / "s.yaml"
    schema.write_text(
        """
name: s
tables:
  - {name: p, rows: 10, columns: [{name: id, type: int, primary_key: true}]}
  - name: c
    rows: 5
    columns: [{name: id, type: int, primary_key: true}, {name: p_id, type: int}]
relationships:
  - {parent_table: p, parent_column: id, child_table: c, child_column: p_id, min_children: 1, max_children: 3}
""",
        encoding="utf-8",
    )
    result = runner.invoke(app, ["generate", str(schema), "-o", str(tmp_path / "out")])
    assert result.exit_code == 1 and "need >=" in result.output
    assert runner.invoke(app, ["validate", str(schema)]).exit_code == 1


def test_validate_ok():
    result = runner.invoke(app, ["validate", ECOM])
    assert result.exit_code == 0
    assert "customers -> products -> orders -> order_items" in result.output
    assert "schema is valid" in result.output


def test_version():
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0 and "testdatacraft" in result.output


def test_parquet_via_cli(tmp_path):
    pytest.importorskip("pyarrow")
    result = runner.invoke(
        app, ["generate", ECOM, "-m", "mixed", "-f", "parquet", "-o", str(tmp_path)]
    )
    assert result.exit_code == 0, result.output
    assert "warning:" in result.output and (tmp_path / "orders.parquet").exists()


def test_check_feasibility_examples():
    for name in ("ecommerce", "food_delivery"):
        assert check_feasibility(load_schema(EXAMPLES / f"{name}.yaml")) == []


def test_check_feasibility_too_many_rows():
    schema = load_schema_from_dict(
        {
            "name": "s",
            "tables": [
                {"name": "p", "rows": 2, "columns": [{"name": "id", "type": "int", "primary_key": True}]},
                {"name": "c", "rows": 50, "columns": [{"name": "p_id", "type": "int"}]},
            ],
            "relationships": [
                {"parent_table": "p", "parent_column": "id", "child_table": "c",
                 "child_column": "p_id", "min_children": 0, "max_children": 5}
            ],
        }
    )
    assert len(check_feasibility(schema)) == 1
