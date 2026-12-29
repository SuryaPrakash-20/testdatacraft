import json
from types import SimpleNamespace

import pytest

from testdatacraft import llm, templates
from testdatacraft.generators import GENERATORS
from testdatacraft.schema import load_schema_from_dict


def schema_dict(**overrides):
    data = {
        "name": "clinic",
        "description": "A small clinic.",
        "tables": [
            {
                "name": "patients",
                "rows": 50,
                "columns": [
                    {"name": "patient_id", "type": "uuid", "primary_key": True},
                    {"name": "full_name", "type": "string", "generator": "person_name"},
                    {"name": "phone", "type": "string", "generator": "phone_in",
                     "nullable": True, "null_pct": 5},
                ],
            },
            {
                "name": "visits",
                "rows": 200,
                "columns": [
                    {"name": "visit_id", "type": "uuid", "primary_key": True},
                    {"name": "patient_id", "type": "uuid"},
                    {"name": "status", "type": "enum",
                     "params": {"values": ["done", "missed"], "weights": [90, 10]}},
                ],
            },
        ],
        "relationships": [
            {"parent_table": "patients", "parent_column": "patient_id",
             "child_table": "visits", "child_column": "patient_id",
             "min_children": 0, "max_children": 10}
        ],
    }
    data.update(overrides)
    return data


GOOD = json.dumps(schema_dict())
REAL_LOOKING_KEY = "sk-ant-api03-" + "x" * 60


class StubClient:
    """Stands in for anthropic.Anthropic(); records every call."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=answer)])


@pytest.fixture(autouse=True)
def no_real_llm(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("TDC_LLM_MODEL", raising=False)


def test_every_generator_is_described_in_the_prompt():
    assert set(llm.GENERATOR_HELP) == set(GENERATORS)
    system, user = llm.build_prompt("  a cafe  ")
    for name in GENERATORS:
        assert f"- {name}:" in system
    assert "<<" not in system and user == "Business description: a cafe"


def test_parse_valid_and_decorated_answers():
    schema, notes = llm.parse_schema(GOOD)
    assert schema.name == "clinic" and notes == []
    fenced = f"Here you go:\n```json\n{GOOD}\n```\nHope it helps"
    assert llm.parse_schema(fenced)[0].name == "clinic"


@pytest.mark.parametrize(
    "answer,message",
    [
        ("sorry, I cannot do that", "did not contain a JSON object"),
        ('{"name": "x", "tables": [', "did not contain a JSON object"),
        ("{'name': 1}", "not valid JSON"),
        ('{"name": "x"}', "schema validation failed"),
        (json.dumps({"name": "x", "tables": []}), "schema validation failed"),
    ],
)
def test_unusable_answers_are_rejected(answer, message):
    with pytest.raises(llm.LLMSchemaError, match=message):
        llm.parse_schema(answer)


def test_unknown_generator_is_rejected():
    data = schema_dict()
    data["tables"][0]["columns"][1]["generator"] = "fancy_name"
    with pytest.raises(llm.LLMSchemaError, match="unknown generator 'fancy_name'"):
        llm.parse_schema(json.dumps(data))


def test_schema_that_cannot_generate_is_rejected():
    data = schema_dict()
    data["tables"][1]["columns"][2]["params"] = {}  # enum without values
    with pytest.raises(llm.LLMSchemaError, match="does not generate"):
        llm.parse_schema(json.dumps(data))


def test_normalize_caps_rows_and_raises_max_children():
    data = schema_dict()
    data["tables"][1]["rows"] = 2_000_000
    data["relationships"][0]["max_children"] = 2
    schema, notes = llm.parse_schema(json.dumps(data))
    assert schema.table("visits").rows == llm.MAX_ROWS
    assert schema.relationships[0].max_children == 200  # 10,000 child rows / 50 parents
    assert any("capped" in n for n in notes) and any("raised" in n for n in notes)


def test_normalize_lowers_min_children():
    data = schema_dict()
    data["relationships"][0].update(min_children=9, max_children=20)
    schema, notes = llm.parse_schema(json.dumps(data))
    assert schema.relationships[0].min_children == 4  # 200 child rows / 50 parents
    assert any("min_children lowered" in n for n in notes)


def test_suggest_schema_happy_path_uses_default_model():
    client = StubClient(GOOD)
    schema, _ = llm.suggest_schema("a small clinic", client=client)
    assert schema.name == "clinic"
    call = client.calls[0]
    assert call["model"] == llm.DEFAULT_MODEL and "JSON" in call["system"]
    assert call["messages"] == [{"role": "user", "content": "Business description: a small clinic"}]


def test_model_can_be_set_by_environment(monkeypatch):
    monkeypatch.setenv("TDC_LLM_MODEL", "my-model")
    client = StubClient(GOOD)
    llm.suggest_schema("a clinic", client=client)
    assert client.calls[0]["model"] == "my-model"


def test_one_repair_round_trip():
    client = StubClient("not json at all", GOOD)
    schema, _ = llm.suggest_schema("a clinic", client=client)
    assert schema.name == "clinic" and len(client.calls) == 2
    retry = client.calls[1]["messages"]
    assert retry[1] == {"role": "assistant", "content": "not json at all"}
    assert "rejected" in retry[2]["content"] and "JSON" in retry[2]["content"]


def test_gives_up_after_the_attempts():
    client = StubClient("nope", "still nope")
    with pytest.raises(llm.LLMSchemaError):
        llm.suggest_schema("a clinic", client=client)
    assert len(client.calls) == 2


def test_empty_description():
    with pytest.raises(ValueError):
        llm.suggest_schema("   ", client=StubClient())
    with pytest.raises(ValueError):
        llm.suggest("")


def test_sdk_failures_become_llm_unavailable():
    client = StubClient(RuntimeError("401 bad key"))
    with pytest.raises(llm.LLMUnavailableError, match="401 bad key"):
        llm.suggest_schema("a clinic", client=client)


def test_default_client_needs_sdk_and_key(monkeypatch):
    monkeypatch.setattr(llm, "find_spec", lambda name: object())  # pretend the SDK is installed
    with pytest.raises(llm.LLMUnavailableError, match="ANTHROPIC_API_KEY"):
        llm._default_client()
    monkeypatch.setattr(llm, "find_spec", lambda name: None)
    with pytest.raises(llm.LLMUnavailableError, match="not installed"):
        llm._default_client()
    assert llm.llm_available() is False


@pytest.mark.parametrize(
    "text,expected",
    [
        ("online clothing store in Chennai", "ecommerce"),
        ("a marketplace for handmade products", "ecommerce"),
        ("private clinic with doctors and patients", "hospital"),
        ("college with students and courses", "education"),
        ("courier company with warehouses and a fleet", "logistics"),
        ("bank that gives home loans", "banking"),
        ("restaurant app with food delivery", "food_delivery"),
        ("payroll and attendance for our staff", "hr"),
        ("xyzzy plugh", None),
    ],
)
def test_template_matching(text, expected):
    assert llm.suggest_template(text) == expected


def test_suggest_uses_llm_when_available():
    result = llm.suggest("a clinic", client=StubClient(GOOD))
    assert result.source == "llm" and result.schema.name == "clinic" and result.template is None


def test_suggest_falls_back_to_a_template_when_llm_fails():
    result = llm.suggest("a private clinic with patients", client=StubClient("bad", "worse"))
    assert result.source == "template" and result.template == "hospital"
    assert any("LLM suggestion failed" in n for n in result.notes)
    assert result.schema == templates.load_template("hospital")


def test_suggest_without_llm_configured():
    result = llm.suggest("online store for shoes")
    assert result.source == "template" and result.template == "ecommerce"
    assert any("No LLM configured" in n for n in result.notes)
    skipped = llm.suggest("online store for shoes", use_llm=False)
    assert not any("No LLM" in n for n in skipped.notes)


def test_suggest_nothing_matches():
    with pytest.raises(ValueError, match="no template matches"):
        llm.suggest("xyzzy plugh", use_llm=False)


def test_suggested_schema_roundtrips_through_the_engine():
    from testdatacraft.engine import generate, validate_data

    schema = load_schema_from_dict(schema_dict())
    assert validate_data(schema, generate(schema, seed=1)) == []


def test_llm_status_names_what_is_missing(monkeypatch):
    monkeypatch.setattr(llm, "find_spec", lambda name: None)
    status = llm.llm_status()
    assert status["available"] is False and "anthropic package" in status["reason"]
    monkeypatch.setattr(llm, "find_spec", lambda name: object())
    assert "ANTHROPIC_API_KEY" in llm.llm_status()["reason"]
    monkeypatch.setenv("ANTHROPIC_API_KEY", REAL_LOOKING_KEY)
    assert llm.llm_status() == {"available": True, "model": llm.DEFAULT_MODEL, "reason": None}
    monkeypatch.setenv("TDC_LLM_MODEL", "other")
    assert llm.llm_status()["model"] == "other"


def test_fallback_note_says_why(monkeypatch):
    monkeypatch.setattr(llm, "find_spec", lambda name: None)
    result = llm.suggest("online store for shoes")
    assert any("No LLM configured: the anthropic package is not installed" in n for n in result.notes)


@pytest.mark.parametrize(
    "text,expected",
    [
        ("patients and doctors", "hospital"),                 # plurals
        ("a hospitel with doctors", "hospital"),              # typo
        ("resturant with menu and meals", "food_delivery"),   # typo
        ("we ship parcels with our trucks", "logistics"),
        ("students enrolled in courses at our academy", "education"),
        ("employees, payroll and leave", "hr"),
    ],
)
def test_matching_handles_plurals_and_typos(text, expected):
    assert llm.rank_templates(text)[0][0] == expected


def test_ranking_orders_by_score_and_skips_non_matches():
    ranked = llm.rank_templates("online store with a payments wallet and a loan product")
    names = [n for n, _ in ranked]
    assert names[0] in {"ecommerce", "banking"} and len(names) >= 2
    assert [score for _, score in ranked] == sorted((s for _, s in ranked), reverse=True)
    assert llm.rank_templates("xyzzy plugh") == []


def test_no_match_raises_with_the_templates_to_choose_from(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(llm.NoTemplateMatch) as caught:
        llm.suggest("xyzzy plugh", use_llm=False)
    assert isinstance(caught.value, ValueError)  # the CLI keeps reporting it as an error
    assert set(caught.value.alternatives) == set(templates.available())
    assert "empty schema" in str(caught.value)


def test_suggestion_lists_the_other_close_templates():
    result = llm.suggest(
        "a clinic with patients and doctors that also runs an online store", use_llm=False
    )
    assert result.template not in result.alternatives and result.alternatives
    assert {result.template, *result.alternatives} >= {"hospital", "ecommerce"}


@pytest.mark.parametrize(
    "raw,cleaned",
    [
        ("sk-ant-abc", "sk-ant-abc"),
        ('"sk-ant-abc"', "sk-ant-abc"),          # cmd: set KEY="..." keeps the quotes
        ("'sk-ant-abc'", "sk-ant-abc"),
        ("  sk-ant-abc \n", "sk-ant-abc"),
        ('" sk-ant-abc "', "sk-ant-abc"),
        ("", ""),
        (None, ""),
    ],
)
def test_clean_api_key(raw, cleaned):
    assert llm.clean_api_key(raw) == cleaned


@pytest.mark.parametrize(
    "key,expected",
    [
        ("", "is empty"),
        ("sk-ant-...", "placeholder"),
        ("sk-ant-unga-real-key", "placeholder"),
        ("<your key>", "placeholder"),
        ("sk-ant-api03-" + "x" * 30 + " " + "y" * 30, "spaces"),
        ("abcdefgh" * 8, "does not start with sk-ant-"),
        ("sk-ant-api03-short", "too short"),
        (REAL_LOOKING_KEY, None),
    ],
)
def test_key_problem(key, expected):
    problem = llm.key_problem(key)
    assert (problem is None) if expected is None else (expected in problem)


def test_quotes_around_the_key_are_forgiven(monkeypatch):
    monkeypatch.setattr(llm, "find_spec", lambda name: object())
    monkeypatch.setenv("ANTHROPIC_API_KEY", f'"{REAL_LOOKING_KEY}"')
    assert llm.llm_status()["available"] is True


def test_a_placeholder_key_is_reported_before_any_call(monkeypatch):
    monkeypatch.setattr(llm, "find_spec", lambda name: object())
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-...")
    status = llm.llm_status()
    assert status["available"] is False and "placeholder" in status["reason"]
    with pytest.raises(llm.LLMUnavailableError, match="placeholder"):
        llm._default_client()


class HttpError(Exception):
    def __init__(self, status_code, text):
        super().__init__(text)
        self.status_code = status_code


@pytest.mark.parametrize(
    "exc,expected",
    [
        (HttpError(401, "invalid x-api-key"), "API key was rejected (401)"),
        (HttpError(400, "Your credit balance is too low"), "no credit"),
        (HttpError(403, "forbidden"), "not allowed"),
        (HttpError(404, "model: nope"), "TDC_LLM_MODEL"),
        (HttpError(429, "slow down"), "Rate limit"),
        (type("APIConnectionError", (Exception,), {})("boom"), "Could not reach"),
        (RuntimeError("something else"), "the LLM call failed: something else"),
    ],
)
def test_errors_say_what_to_do(exc, expected):
    message = llm.explain_error(exc)
    assert expected in message
    assert str(exc) in message  # the original text is kept for debugging


def test_check_connection_reports_success_and_failure():
    ok, message = llm.check_connection(client=StubClient("OK"), model="m")
    assert ok and "works" in message
    bad = StubClient(HttpError(401, "invalid x-api-key"))
    ok, message = llm.check_connection(client=bad, model="m")
    assert not ok and "rejected (401)" in message
    assert bad.calls[0]["max_tokens"] == 16  # a tiny request


def test_check_connection_without_setup(monkeypatch):
    monkeypatch.setattr(llm, "find_spec", lambda name: None)
    ok, message = llm.check_connection()
    assert not ok and "anthropic package" in message
