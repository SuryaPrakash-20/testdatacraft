import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from testdatacraft.cli import app
from testdatacraft.engine import check_feasibility
from testdatacraft.schema import load_schema, load_schema_from_dict

runner = CliRunner()


@pytest.fixture(autouse=True)
def isolated_cwd(tmp_path, monkeypatch):
    """Commands default to relative paths (schema.yaml, output/). Run every test in an empty
    folder so a file left in the project folder can never change a result."""
    monkeypatch.chdir(tmp_path)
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
    assert result.exit_code == 1
    assert "not a schema file or a built-in template" in result.output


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


def test_profiles_command():
    result = runner.invoke(app, ["profiles"])
    assert result.exit_code == 0
    for name in ("demo", "functional", "pipeline_testing", "load_testing"):
        assert name in result.output


def test_pipeline_testing_profile(tmp_path):
    result = runner.invoke(app, ["generate", ECOM, "-p", "pipeline_testing", "-o", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert "profile: pipeline_testing" in result.output and "injected:" in result.output
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["mode"] == "mixed" and manifest["events"]


def test_demo_profile_is_clean_without_manifest(tmp_path):
    result = runner.invoke(app, ["generate", ECOM, "--profile", "demo", "-o", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert not (tmp_path / "manifest.json").exists()
    assert "injected:" not in result.output


def test_explicit_options_override_profile(tmp_path):
    result = runner.invoke(
        app,
        ["generate", ECOM, "-p", "pipeline_testing", "-m", "clean", "-f", "jsonl", "-o", str(tmp_path)],
    )
    assert result.exit_code == 0, result.output
    assert (tmp_path / "orders.jsonl").exists()
    assert json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))["events"] == []
    no_manifest = tmp_path / "nm"
    runner.invoke(app, ["generate", ECOM, "-p", "pipeline_testing", "--no-manifest", "-o", str(no_manifest)])
    assert not (no_manifest / "manifest.json").exists()


def test_scale_option(tmp_path):
    result = runner.invoke(app, ["generate", ECOM, "--scale", "2", "-o", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert "scale: x2" in result.output
    lines = (tmp_path / "customers.csv").read_text(encoding="utf-8").splitlines()
    assert len(lines) - 1 == 400


def test_load_testing_profile_falls_back_to_csv_without_pyarrow(tmp_path, monkeypatch):
    import testdatacraft.cli as cli

    monkeypatch.setattr(cli, "find_spec", lambda name: None)
    result = runner.invoke(
        app, ["generate", ECOM, "-p", "load_testing", "--scale", "1", "-o", str(tmp_path)]
    )
    assert result.exit_code == 0, result.output
    assert "falls back to csv" in result.output
    assert (tmp_path / "orders.csv").exists()


def test_unknown_profile(tmp_path):
    result = runner.invoke(app, ["generate", ECOM, "-p", "nope", "-o", str(tmp_path)])
    assert result.exit_code == 1 and "unknown profile" in result.output


def test_drift_command(tmp_path):
    result = runner.invoke(app, ["drift", ECOM, "-b", "3", "-o", str(tmp_path)])
    assert result.exit_code == 0, result.output
    for name in ("batch_001", "batch_002", "batch_003"):
        assert (tmp_path / name / "customers.csv").exists()
    assert "batch_002: 2 schema changes" in result.output
    manifest = json.loads((tmp_path / "drift_manifest.json").read_text(encoding="utf-8"))
    assert [b["batch"] for b in manifest["batches"]] == [1, 2, 3]


def test_drift_ops_option_and_errors(tmp_path):
    ok = runner.invoke(app, ["drift", ECOM, "--ops", "add,reorder", "-o", str(tmp_path)])
    assert ok.exit_code == 0, ok.output
    bad = runner.invoke(app, ["drift", ECOM, "--ops", "explode", "-o", str(tmp_path / "x")])
    assert bad.exit_code == 1 and "unknown drift operation" in bad.output
    zero = runner.invoke(app, ["drift", ECOM, "--batches", "0"])
    assert zero.exit_code == 2


def test_drift_same_seed_same_output(tmp_path):
    for sub in ("a", "b"):
        runner.invoke(app, ["drift", ECOM, "-s", "9", "-o", str(tmp_path / sub)])
    assert (tmp_path / "a" / "drift_manifest.json").read_bytes() == (
        tmp_path / "b" / "drift_manifest.json"
    ).read_bytes()
    assert (tmp_path / "a" / "batch_003" / "orders.csv").read_bytes() == (
        tmp_path / "b" / "batch_003" / "orders.csv"
    ).read_bytes()


def test_templates_command():
    result = runner.invoke(app, ["templates"])
    assert result.exit_code == 0
    for name in ("hospital", "banking", "hr", "education", "logistics"):
        assert name in result.output


def test_generate_from_template_name(tmp_path):
    result = runner.invoke(app, ["generate", "hospital", "-p", "demo", "-o", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "patients.csv").exists() and (tmp_path / "billing.csv").exists()
    assert runner.invoke(app, ["generate", "template:banking", "-o", str(tmp_path / "b")]).exit_code == 0
    assert runner.invoke(app, ["validate", "logistics"]).exit_code == 0
    assert runner.invoke(app, ["drift", "hr", "-b", "2", "-o", str(tmp_path / "d")]).exit_code == 0


def test_unknown_template_name():
    result = runner.invoke(app, ["generate", "no_such_domain"])
    assert result.exit_code == 1 and "hospital" in result.output


def test_init_copies_template(tmp_path):
    target = tmp_path / "mine.yaml"
    result = runner.invoke(app, ["init", "hospital", "-o", str(target)])
    assert result.exit_code == 0, result.output
    assert target.read_text(encoding="utf-8").startswith("name: hospital")
    again = runner.invoke(app, ["init", "hospital", "-o", str(target)])
    assert again.exit_code == 1 and "already exists" in again.output
    assert runner.invoke(app, ["init", "hospital", "-o", str(target), "--force"]).exit_code == 0
    assert runner.invoke(app, ["init", "nope", "-o", str(tmp_path / "x.yaml")]).exit_code == 1
    assert runner.invoke(app, ["generate", str(target), "-o", str(tmp_path / "out")]).exit_code == 0


def test_infer_from_column_names(tmp_path):
    target = tmp_path / "shop.yaml"
    result = runner.invoke(
        app,
        [
            "infer",
            "-t", "customers=customer_id,full_name,email",
            "-t", "orders=order_id,customer_id,order_date,total_amount",
            "-n", "shop", "-o", str(target),
        ],
    )
    assert result.exit_code == 0, result.output
    assert "-> customers" in result.output and "wrote" in result.output
    assert runner.invoke(app, ["generate", str(target), "-o", str(tmp_path / "out")]).exit_code == 0


def test_infer_from_csv_files(tmp_path):
    gen = runner.invoke(app, ["generate", "education", "-o", str(tmp_path / "csv")])
    assert gen.exit_code == 0, gen.output
    target = tmp_path / "copy.yaml"
    files = [str(tmp_path / "csv" / f"{t}.csv") for t in ("students", "courses", "enrollments")]
    result = runner.invoke(app, ["infer", *files, "-o", str(target)])
    assert result.exit_code == 0, result.output
    assert "enrollments" in result.output and "-> students" in result.output
    assert runner.invoke(app, ["generate", str(target), "-o", str(tmp_path / "out")]).exit_code == 0


def test_infer_argument_errors(tmp_path):
    assert runner.invoke(app, ["infer"]).exit_code == 1
    bad = runner.invoke(app, ["infer", "-t", "orders"])
    assert bad.exit_code == 1 and "name=col1" in bad.output
    (tmp_path / "schema.yaml").write_text("x", encoding="utf-8")  # a clash must not hide it
    still_bad = runner.invoke(app, ["infer", "-t", "orders"])
    assert still_bad.exit_code == 1 and "name=col1" in still_bad.output
    both = runner.invoke(app, ["infer", ECOM, "-t", "a=b"])
    assert both.exit_code == 1
    existing = tmp_path / "s.yaml"
    existing.write_text("x", encoding="utf-8")
    assert runner.invoke(app, ["infer", "-t", "a=id", "-o", str(existing)]).exit_code == 1


def test_suggest_without_llm_writes_the_closest_template(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    target = tmp_path / "s.yaml"
    result = runner.invoke(app, ["suggest", "online clothing store in Chennai", "-o", str(target)])
    assert result.exit_code == 0, result.output
    assert "source: template" in result.output and "Closest template: ecommerce" in result.output
    assert runner.invoke(app, ["generate", str(target), "-o", str(tmp_path / "out")]).exit_code == 0
    again = runner.invoke(app, ["suggest", "online store", "-o", str(target)])
    assert again.exit_code == 1 and "already exists" in again.output


def test_suggest_no_match(tmp_path):
    result = runner.invoke(app, ["suggest", "xyzzy plugh", "--no-llm", "-o", str(tmp_path / "s.yaml")])
    assert result.exit_code == 1 and "no template matches" in result.output


def test_serve_command(monkeypatch):
    import uvicorn

    import testdatacraft.cli as cli

    seen = {}
    monkeypatch.setattr(uvicorn, "run", lambda target, **kw: seen.update(target=target, **kw))
    result = runner.invoke(app, ["serve", "--port", "9100"])
    assert result.exit_code == 0, result.output
    assert seen == {"target": "testdatacraft.api:app", "host": "127.0.0.1", "port": 9100}
    monkeypatch.setattr(cli, "find_spec", lambda name: None)
    missing = runner.invoke(app, ["serve"])
    assert missing.exit_code == 1 and "FastAPI" in missing.output


def test_llm_check_explains_a_missing_setup(monkeypatch):
    import testdatacraft.cli as cli
    from testdatacraft import llm

    monkeypatch.setattr(cli, "find_spec", lambda name: object())
    monkeypatch.setattr(llm, "find_spec", lambda name: object())
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    result = runner.invoke(app, ["llm-check"])
    assert result.exit_code == 1
    assert "ANTHROPIC_API_KEY : NOT set" in result.output and "problem" in result.output

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-...")
    bad = runner.invoke(app, ["llm-check"])
    assert bad.exit_code == 1 and "placeholder" in bad.output


def test_llm_check_never_prints_the_key(monkeypatch):
    import testdatacraft.cli as cli
    from testdatacraft import llm

    key = "sk-ant-api03-" + "SECRETSECRET" * 5
    monkeypatch.setattr(cli, "find_spec", lambda name: object())
    monkeypatch.setattr(llm, "find_spec", lambda name: object())
    monkeypatch.setenv("ANTHROPIC_API_KEY", f'"{key}"')
    result = runner.invoke(app, ["llm-check", "--no-ping"])
    assert result.exit_code == 0, result.output
    assert "SECRET" not in result.output and f"{len(key)} characters" in result.output
    monkeypatch.setattr(llm, "check_connection", lambda: (True, "The API key works (m)."))
    assert "works" in runner.invoke(app, ["llm-check"]).output
    monkeypatch.setattr(llm, "check_connection", lambda: (False, "The API key was rejected (401)"))
    rejected = runner.invoke(app, ["llm-check"])
    assert rejected.exit_code == 1 and "rejected" in rejected.output
