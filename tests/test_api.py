import io
import json
import zipfile
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from testdatacraft import llm, templates  # noqa: E402
from testdatacraft.api import create_app  # noqa: E402

client = TestClient(create_app(web_dir=None))


def schema_json(name="hospital"):
    return templates.load_template(name).model_dump(mode="json")


def zip_names(response) -> set[str]:
    return set(zipfile.ZipFile(io.BytesIO(response.content)).namelist())


def test_health_and_meta():
    assert client.get("/api/health").json()["status"] == "ok"
    meta = client.get("/api/meta").json()
    assert {t["name"] for t in meta["templates"]} >= {"hospital", "banking", "hr"}
    assert {p["name"] for p in meta["profiles"]} == {
        "demo", "functional", "pipeline_testing", "load_testing"
    }
    assert "csv" in meta["formats"] and "uuid" in meta["column_types"]
    assert any(g["name"] == "phone_in" and g["help"] for g in meta["generators"])
    assert set(meta["drift_ops"]) == {"add_column", "drop_column", "rename_column",
                                      "change_type", "reorder_columns"}
    assert meta["llm"]["available"] in (True, False)


def test_template_endpoint():
    body = client.get("/api/templates/hr").json()
    assert body["name"] == "hr" and [t["name"] for t in body["tables"]][0] == "departments"
    assert client.get("/api/templates/nope").status_code == 404


def test_check_valid_schema():
    body = client.post("/api/schema/check", json={"schema": schema_json()}).json()
    assert body["valid"] is True and body["errors"] == [] and body["total_rows"] == 1925


def test_check_reports_errors_with_table_and_column_names():
    schema = schema_json()
    schema["tables"][0]["columns"][2]["null_pct"] = 500  # patients.age
    body = client.post("/api/schema/check", json={"schema": schema}).json()
    assert body["valid"] is False
    error = body["errors"][0]
    assert error["table"] == "patients" and error["column"] == "age"
    assert error["field"] == "null_pct" and "100" in error["message"]


def test_check_reports_generation_problems():
    schema = schema_json("banking")
    schema["tables"][1]["rows"] = 5  # too few accounts for 200 customers with min 1 each
    body = client.post("/api/schema/check", json={"schema": schema}).json()
    assert body["valid"] is False and "need" in body["errors"][0]["message"]


def test_yaml_roundtrip():
    schema = schema_json("education")
    text = client.post("/api/schema/yaml", json={"schema": schema}).json()["yaml"]
    assert text.startswith("name: education")
    back = client.post("/api/schema/from-yaml", json={"yaml": text}).json()
    assert back == schema
    assert client.post("/api/schema/from-yaml", json={"yaml": "a: [1"}).status_code == 400
    assert client.post("/api/schema/from-yaml", json={"yaml": "- x"}).status_code == 400


def test_infer_from_uploaded_csvs():
    files = [
        ("files", ("customers.csv", b"customer_id,city\n1,Madurai\n2,Salem\n3,Chennai\n", "text/csv")),
        ("files", ("orders.csv", b"order_id,customer_id,total_amount\n10,1,99.5\n11,2,20.0\n", "text/csv")),
    ]
    body = client.post("/api/schema/infer", files=files).json()
    assert [t["name"] for t in body["schema"]["tables"]] == ["customers", "orders"]
    assert body["schema"]["relationships"][0]["parent_table"] == "customers"
    assert any("-> customers" in line for line in body["summary"])
    bad = client.post("/api/schema/infer", files=[("files", ("x.csv", b"", "text/csv"))])
    assert bad.status_code == 400


def test_suggest_without_llm_uses_a_template(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    body = client.post(
        "/api/schema/suggest", json={"description": "online clothing store in Chennai"}
    ).json()
    assert body["source"] == "template" and body["template"] == "ecommerce"
    assert body["schema"]["name"] == "ecommerce" and body["notes"]
    assert {a["name"] for a in body["alternatives"]} <= {t["name"] for t in client.get("/api/meta").json()["templates"]}
    assert client.post("/api/schema/suggest", json={"description": ""}).status_code == 422


def test_suggest_with_a_model(monkeypatch):
    answer = json.dumps(
        {
            "name": "cafe",
            "tables": [{"name": "drinks", "rows": 30, "columns": [
                {"name": "drink_id", "type": "uuid", "primary_key": True},
                {"name": "drink_name", "type": "string", "generator": "word"}]}],
        }
    )

    class Stub:
        messages = SimpleNamespace(
            create=lambda **kw: SimpleNamespace(content=[SimpleNamespace(type="text", text=answer)])
        )

    monkeypatch.setattr(llm, "llm_available", lambda: True)
    monkeypatch.setattr(llm, "_default_client", lambda: Stub())
    body = client.post("/api/schema/suggest", json={"description": "a small cafe"}).json()
    assert body["source"] == "llm" and body["schema"]["name"] == "cafe"


def test_generate_preview_and_manifest():
    body = client.post(
        "/api/generate",
        json={"schema": schema_json(), "profile": "pipeline_testing", "seed": 7, "preview_rows": 5},
    ).json()
    assert body["settings"]["mode"] == "mixed" and body["settings"]["seed"] == 7
    names = [t["name"] for t in body["tables"]]
    assert names == ["patients", "doctors", "appointments", "billing"]
    patients = body["tables"][0]
    assert len(patients["preview"]) == 5 and patients["rows"] >= 300
    assert set(patients["preview"][0]) == set(patients["columns"])
    assert body["injected"]["cell_changes"] > 0 and body["events"]
    assert body["manifest_summary"]["patients"]["rows_clean"] == 300


def test_generate_is_reproducible_and_respects_overrides():
    request = {"schema": schema_json("hr"), "profile": "pipeline_testing", "mode": "clean",
               "seed": 3, "scale": 0.5}
    a = client.post("/api/generate", json=request).json()
    b = client.post("/api/generate", json=request).json()
    assert a == b
    assert a["injected"] == {"cell_changes": 0, "duplicate_rows": 0}
    assert {t["name"]: t["rows"] for t in a["tables"]}["employees"] == 75


def test_edited_row_counts_flow_through():
    schema = schema_json("hospital")
    schema["tables"][1]["rows"] = 40  # doctors
    body = client.post("/api/generate", json={"schema": schema, "mode": "clean"}).json()
    assert {t["name"]: t["rows"] for t in body["tables"]}["doctors"] == 40


def test_generate_errors():
    bad_profile = client.post("/api/generate", json={"schema": schema_json(), "profile": "nope"})
    assert bad_profile.status_code == 400 and "unknown profile" in bad_profile.json()["detail"]
    invalid = schema_json()
    invalid["tables"][0]["columns"][0]["type"] = "text"
    resp = client.post("/api/generate", json={"schema": invalid})
    assert resp.status_code == 422 and resp.json()["detail"]["errors"][0]["table"] == "patients"
    assert client.post("/api/generate", json={"schema": schema_json(), "scale": 0}).status_code == 422


def test_too_many_rows_is_refused_before_generating():
    schema = schema_json("hr")
    schema["tables"][2]["rows"] = 1_500_000  # attendance
    schema["relationships"][1]["max_children"] = 100_000
    resp = client.post("/api/generate", json={"schema": schema})
    assert resp.status_code == 413 and "tdc command" in resp.json()["detail"]
    scaled = client.post("/api/generate", json={"schema": schema_json("logistics"),
                                                "profile": "load_testing", "scale": 100})
    assert scaled.status_code == 200  # 525k rows is within the limit


def test_download_zip_and_csv_options():
    resp = client.post(
        "/api/download",
        json={"schema": schema_json("hr"), "profile": "pipeline_testing", "csv_delimiter": "|"},
    )
    assert resp.status_code == 200 and resp.headers["content-type"] == "application/zip"
    assert "hr_mixed.zip" in resp.headers["content-disposition"]
    assert zip_names(resp) == {"departments.csv", "employees.csv", "attendance.csv",
                               "payroll.csv", "manifest.json"}
    header = zipfile.ZipFile(io.BytesIO(resp.content)).read("departments.csv").decode()
    assert header.splitlines()[0] == "department_id|department_name|location"


def test_download_matches_preview_data():
    request = {"schema": schema_json("education"), "mode": "clean", "seed": 5, "preview_rows": 3}
    preview = client.post("/api/generate", json=request).json()["tables"][1]["preview"]
    resp = client.post("/api/download", json=request)
    lines = zipfile.ZipFile(io.BytesIO(resp.content)).read("courses.csv").decode().splitlines()
    assert lines[1].split(",")[0] == str(preview[0]["course_id"])


def test_drift_preview_and_download():
    request = {"schema": schema_json("banking"), "batches": 3, "ops_per_batch": 2, "seed": 9}
    preview = client.post("/api/drift/preview", json=request).json()["batches"]
    assert [b["batch"] for b in preview] == [1, 2, 3] and preview[0]["changes"] == []
    assert len(preview[1]["changes"]) == 2 and "customers" in preview[2]["schema"]
    resp = client.post("/api/drift/download", json=request)
    assert "drift_manifest.json" in zip_names(resp) and "batch_003/loans.csv" in zip_names(resp)
    manifest = json.loads(zipfile.ZipFile(io.BytesIO(resp.content)).read("drift_manifest.json"))
    assert [b["changes"] for b in manifest["batches"]] == [b["changes"] for b in preview]


def test_drift_rejects_unknown_operations():
    resp = client.post("/api/drift/preview",
                       json={"schema": schema_json(), "ops": ["explode"]})
    assert resp.status_code == 400 and "unknown drift operation" in resp.json()["detail"]


def test_serves_the_built_web_app(tmp_path):
    (tmp_path / "index.html").write_text("<html>TestDataCraft UI</html>", encoding="utf-8")
    web = TestClient(create_app(web_dir=tmp_path))
    assert "TestDataCraft UI" in web.get("/").text
    assert web.get("/api/health").status_code == 200  # the API still wins


def test_no_web_app_means_no_root_page(tmp_path):
    assert TestClient(create_app(web_dir=tmp_path)).get("/").status_code == 404


def test_cors_allows_the_dev_server():
    resp = client.options(
        "/api/generate",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST"},
    )
    assert resp.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_check_points_at_the_relationship_and_offers_a_fix():
    schema = schema_json("ecommerce")
    schema["tables"][0]["rows"] = 20  # customers
    body = client.post("/api/schema/check", json={"schema": schema}).json()
    assert body["valid"] is False
    [error] = body["errors"]
    assert error["relationship"] == 0 and error["fix"] == {"max_children": 40}
    assert "customers -> orders" in error["message"]

    schema["relationships"][0]["max_children"] = 40  # apply the suggested fix
    assert client.post("/api/schema/check", json={"schema": schema}).json()["valid"] is True


def test_removing_a_relationship_clears_the_error():
    schema = schema_json("ecommerce")
    schema["tables"][0]["rows"] = 20
    schema["relationships"] = schema["relationships"][1:]  # drop customers -> orders
    assert client.post("/api/schema/check", json={"schema": schema}).json()["valid"] is True
    assert client.post("/api/generate", json={"schema": schema, "mode": "clean"}).status_code == 200


def test_relationship_errors_say_which_relationship():
    schema = schema_json("hospital")
    schema["relationships"][1]["min_children"] = -1
    error = client.post("/api/schema/check", json={"schema": schema}).json()["errors"][0]
    assert error["relationship"] == 1 and error["field"] == "min_children"
    assert {"table", "column", "field", "fix"} <= set(error)

    schema = schema_json("hospital")
    schema["relationships"][1]["child_table"] = "nope"
    message = client.post("/api/schema/check", json={"schema": schema}).json()["errors"][0]["message"]
    assert "doctors -> nope" in message and "unknown table 'nope'" in message


def test_meta_explains_why_the_llm_is_unavailable(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(llm, "find_spec", lambda name: object())
    status = client.get("/api/meta").json()["llm"]
    assert status["available"] is False and "ANTHROPIC_API_KEY" in status["reason"]
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-api03-" + "x" * 60)
    assert client.get("/api/meta").json()["llm"] == {
        "available": True, "model": llm.DEFAULT_MODEL, "reason": None
    }


def test_no_matching_template_is_not_a_dead_end():
    resp = client.post("/api/schema/suggest", json={"description": "xyzzy plugh"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["schema"] is None and body["source"] == "none"
    assert "no template matches" in body["notes"][0]
    names = {a["name"] for a in body["alternatives"]}
    assert {"hospital", "banking", "ecommerce"} <= names
    assert all(a["description"] for a in body["alternatives"])


def test_suggest_lists_other_close_templates(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    body = client.post(
        "/api/schema/suggest",
        json={"description": "a clinic with patients and doctors that also runs an online store"},
    ).json()
    alternatives = [a["name"] for a in body["alternatives"]]
    assert body["template"] != alternatives[0]
    assert {body["template"], *alternatives} >= {"hospital", "ecommerce"}


def generate_request(**changes):
    return {"schema": schema_json("hospital"), "mode": "clean", "seed": 5, "preview_rows": 3, **changes}


def test_rows_endpoint_pages_through_a_table():
    first = client.post("/api/generate", json=generate_request()).json()
    rid = first["result_id"]
    page1 = client.get("/api/rows", params={"result_id": rid, "table": "patients", "limit": 100}).json()
    assert page1["total"] == 300 and page1["offset"] == 0 and len(page1["rows"]) == 100
    assert page1["columns"] == first["tables"][0]["columns"]
    assert page1["rows"][:3] == first["tables"][0]["preview"]  # same rows as the preview

    page2 = client.get("/api/rows", params={"result_id": rid, "table": "patients", "offset": 100, "limit": 100}).json()
    page3 = client.get("/api/rows", params={"result_id": rid, "table": "patients", "offset": 200, "limit": 100}).json()
    ids = [r["patient_id"] for p in (page1, page2, page3) for r in p["rows"]]
    assert len(ids) == 300 and len(set(ids)) == 300

    last = client.get("/api/rows", params={"result_id": rid, "table": "patients", "offset": 290, "limit": 50}).json()
    assert len(last["rows"]) == 10
    beyond = client.get("/api/rows", params={"result_id": rid, "table": "patients", "offset": 900}).json()
    assert beyond["rows"] == [] and beyond["total"] == 300


def test_pages_match_the_downloaded_files():
    request = generate_request(preview_rows=1)
    rid = client.post("/api/generate", json=request).json()["result_id"]
    rows = client.get("/api/rows", params={"result_id": rid, "table": "doctors", "limit": 500}).json()["rows"]
    zipped = client.post("/api/download", json=request)
    lines = zipfile.ZipFile(io.BytesIO(zipped.content)).read("doctors.csv").decode().splitlines()
    assert [line.split(",")[0] for line in lines[1:]] == [r["doctor_id"] for r in rows]


def test_same_request_gives_the_same_result_id_and_settings_change_it():
    a = client.post("/api/generate", json=generate_request()).json()["result_id"]
    b = client.post("/api/generate", json=generate_request(preview_rows=50, format="jsonl")).json()["result_id"]
    assert a == b  # preview size and file format do not change the data
    assert client.post("/api/generate", json=generate_request(seed=6)).json()["result_id"] != a
    assert client.post("/api/generate", json=generate_request(mode="mixed")).json()["result_id"] != a


def test_repeat_requests_reuse_the_generated_data(monkeypatch):
    from testdatacraft import service

    calls = []
    real = service.run_generation
    monkeypatch.setattr(service, "run_generation", lambda *a, **k: calls.append(1) or real(*a, **k))
    fresh = TestClient(create_app(web_dir=None))
    request = generate_request(seed=77)
    fresh.post("/api/generate", json=request)
    fresh.post("/api/generate", json=request)
    fresh.post("/api/download", json=request)
    assert len(calls) == 1


def test_rows_errors():
    rid = client.post("/api/generate", json=generate_request()).json()["result_id"]
    gone = client.get("/api/rows", params={"result_id": "nope", "table": "patients"})
    assert gone.status_code == 404 and "generate again" in gone.json()["detail"]
    bad = client.get("/api/rows", params={"result_id": rid, "table": "nope"})
    assert bad.status_code == 400 and "unknown table" in bad.json()["detail"]
    assert client.get("/api/rows", params={"result_id": rid, "table": "patients", "limit": 501}).status_code == 422
    assert client.get("/api/rows", params={"result_id": rid, "table": "patients", "offset": -1}).status_code == 422


def test_old_results_are_dropped_when_the_row_budget_is_used():
    small = TestClient(create_app(web_dir=None, cache_rows=2500))  # one hospital result is 1,925 rows
    first = small.post("/api/generate", json=generate_request(seed=1)).json()["result_id"]
    assert small.get("/api/rows", params={"result_id": first, "table": "patients"}).status_code == 200
    second = small.post("/api/generate", json=generate_request(seed=2)).json()["result_id"]
    assert small.get("/api/rows", params={"result_id": second, "table": "patients"}).status_code == 200
    assert small.get("/api/rows", params={"result_id": first, "table": "patients"}).status_code == 404


def test_llm_check_endpoint(monkeypatch):
    monkeypatch.setattr(llm, "check_connection", lambda: (False, "The API key was rejected (401)"))
    assert client.post("/api/llm/check").json() == {"ok": False, "message": "The API key was rejected (401)"}
    monkeypatch.setattr(llm, "check_connection", lambda: (True, "The API key works (m)."))
    assert client.post("/api/llm/check").json()["ok"] is True


def test_a_rejected_key_gives_a_helpful_suggestion_note(monkeypatch):
    class Rejecting:
        class messages:
            @staticmethod
            def create(**kwargs):
                err = Exception("invalid x-api-key")
                err.status_code = 401
                raise err

    monkeypatch.setattr(llm, "llm_available", lambda: True)
    monkeypatch.setattr(llm, "_default_client", lambda: Rejecting())
    body = client.post("/api/schema/suggest", json={"description": "a private clinic"}).json()
    assert body["source"] == "template"
    assert any("rejected (401)" in n and "console.anthropic.com" in n for n in body["notes"])
