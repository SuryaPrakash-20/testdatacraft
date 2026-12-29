"""Schema suggestion from a plain-English description.

The language model only designs the *schema* (tables, columns, generators, relationships).
All data is still produced by the normal seeded engine, so it stays reproducible and valid.
Everything the model returns is validated before use, and without an API key the description
is matched against the built-in templates instead.

Only the description text is sent to the model. No data and no sample files are sent.
"""

from __future__ import annotations

import difflib
import json
import os
import re
from dataclasses import dataclass, field
from importlib.util import find_spec
from typing import Any

from . import templates
from .engine import fix_cardinality
from .generators import GENERATORS
from .schema import ColumnType, SchemaSpec

DEFAULT_MODEL = "claude-sonnet-5-6"
MAX_ROWS = 10_000

GENERATOR_HELP = {
    "uuid": "random UUID (default for type uuid)",
    "sequence": "1, 2, 3, ... (default for int primary keys); params: start",
    "int": "random integer; params: min, max",
    "decimal": "random decimal; params: min, max, places",
    "bool": "true or false; params: p_true (0 to 1)",
    "enum": "pick from a list; params: values (list), weights (optional list of numbers)",
    "date": "date; params: start, end (YYYY-MM-DD)",
    "datetime": "timestamp; params: start, end (YYYY-MM-DDTHH:MM:SS)",
    "person_name": "Indian full name",
    "email": "email address",
    "city": "Indian city",
    "word": "a single random word (use for names of things such as products or courses)",
    "phone_in": "Indian mobile number",
    "pincode": "6 digit Indian postal code",
    "address": "street address",
    "company": "company or business name",
    "job_title": "job title",
    "sentence": "a short sentence (notes, descriptions, remarks)",
    "url": "web address",
    "upi_id": "UPI id like name12@okaxis",
    "pan_number": "PAN format value (fake)",
    "ifsc_code": "IFSC format value (fake)",
    "account_number": "bank account number; params: digits",
    "vehicle_number": "Indian vehicle registration like TN01AB1234",
}


class LLMError(RuntimeError):
    pass


class LLMUnavailableError(LLMError):
    """No API key, SDK not installed, or the call itself failed."""


class LLMSchemaError(LLMError):
    """The model answered, but not with a usable schema."""


@dataclass
class Suggestion:
    schema: SchemaSpec
    source: str  # "llm" or "template"
    notes: list[str] = field(default_factory=list)
    template: str | None = None
    alternatives: list[str] = field(default_factory=list)


PLACEHOLDERS = ("...", "your", "unga", "paste", "real-key", "<", ">")


def clean_api_key(raw: str | None) -> str:
    """The key without the spaces and quote marks that creep in when it is set in a shell."""
    key = (raw or "").strip()
    while len(key) >= 2 and key[0] == key[-1] and key[0] in "\"'":
        key = key[1:-1].strip()
    return key


def key_problem(key: str) -> str | None:
    """What is obviously wrong with a key, without sending it anywhere."""
    if not key:
        return "is empty"
    if any(p in key.lower() for p in PLACEHOLDERS):
        return "still contains placeholder text from the instructions: put your real key there"
    if any(ch.isspace() for ch in key):
        return "contains spaces or line breaks"
    if not key.startswith("sk-ant-"):
        return "does not start with sk-ant-: copy the full key from console.anthropic.com"
    if len(key) < 40:
        return "is too short, it looks cut off"
    return None


def llm_status() -> dict[str, Any]:
    """Whether the LLM can be used, and if not, exactly what is missing."""
    reason = None
    key = clean_api_key(os.environ.get("ANTHROPIC_API_KEY"))
    if find_spec("anthropic") is None:
        reason = "the anthropic package is not installed"
    elif not key:
        reason = "the ANTHROPIC_API_KEY environment variable is not set"
    elif problem := key_problem(key):
        reason = f"the ANTHROPIC_API_KEY {problem}"
    return {
        "available": reason is None,
        "model": os.environ.get("TDC_LLM_MODEL", DEFAULT_MODEL),
        "reason": reason,
    }


def llm_available() -> bool:
    return bool(llm_status()["available"])


SYSTEM_PROMPT = """You design relational test-data schemas for ETL pipeline testing.
Answer with ONE JSON object and nothing else: no markdown, no explanation.

JSON shape:
{
  "name": "snake_case_name",
  "description": "one sentence",
  "tables": [
    {
      "name": "customers",
      "rows": 200,
      "columns": [
        {"name": "customer_id", "type": "uuid", "primary_key": true},
        {"name": "full_name", "type": "string", "generator": "person_name"},
        {"name": "phone", "type": "string", "generator": "phone_in",
         "nullable": true, "null_pct": 5},
        {"name": "status", "type": "enum",
         "params": {"values": ["active", "inactive"], "weights": [90, 10]}}
      ]
    }
  ],
  "relationships": [
    {"parent_table": "customers", "parent_column": "customer_id",
     "child_table": "orders", "child_column": "customer_id",
     "min_children": 0, "max_children": 10}
  ]
}

Column types: <<TYPES>>.
Generators (the "generator" field is optional; every type has a default):
<<GENERATORS>>

Rules:
- 3 to 6 tables, 4 to 9 columns each, realistic snake_case names for the described business.
- Every table has exactly one primary key column named <table_singular>_id or id.
- A foreign key column has the same name and the same type as the parent's key and is listed
  in "relationships". Use "uuid" keys everywhere unless there is a reason not to.
- "rows": parent tables 20 to 500, child tables larger. For every relationship the child's rows
  must satisfy parent_rows * min_children <= child_rows <= parent_rows * max_children.
- Use "enum" with realistic values for statuses, categories and payment methods.
- Put "nullable": true with a "null_pct" on a few optional columns.
- Never put real people, real accounts or real identifiers in the schema.
"""


def build_prompt(description: str) -> tuple[str, str]:
    generators = "\n".join(f"- {name}: {text}" for name, text in GENERATOR_HELP.items())
    types = ", ".join(t.value for t in ColumnType)
    system = SYSTEM_PROMPT.replace("<<TYPES>>", types).replace("<<GENERATORS>>", generators)
    return system, f"Business description: {description.strip()}"


def _extract_json(text: str) -> dict[str, Any]:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.IGNORECASE)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start < 0 or end <= start:
        raise LLMSchemaError("the answer did not contain a JSON object")
    try:
        data = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError as exc:
        raise LLMSchemaError(f"the answer was not valid JSON ({exc.msg})") from None
    if not isinstance(data, dict):
        raise LLMSchemaError("the answer must be a JSON object")
    return data


def normalize_schema(schema: SchemaSpec) -> tuple[SchemaSpec, list[str]]:
    """Cap row counts and widen cardinalities so a sensible suggestion is not rejected on
    arithmetic. Returns the fixed schema and a note for each change."""
    notes: list[str] = []
    fixed = schema.model_copy(deep=True)
    for table in fixed.tables:
        if table.rows > MAX_ROWS:
            notes.append(f"{table.name}: rows capped at {MAX_ROWS:,}")
            table.rows = MAX_ROWS
    fixed, fixes = fix_cardinality(fixed)
    notes += fixes
    return fixed, notes


def parse_schema(text: str) -> tuple[SchemaSpec, list[str]]:
    """Turn a model answer into a validated schema, or raise LLMSchemaError with the reason."""
    from .service import check_schema  # local import: service pulls in the whole engine

    data = _extract_json(text)
    try:
        schema = SchemaSpec.model_validate(data)
    except ValueError as exc:
        lines = [ln.strip() for ln in str(exc).splitlines() if ln.strip()]
        raise LLMSchemaError("schema validation failed: " + "; ".join(lines[:6])) from None
    for table in schema.tables:
        for col in table.columns:
            if col.generator and col.generator not in GENERATORS:
                raise LLMSchemaError(
                    f"{table.name}.{col.name} uses unknown generator '{col.generator}'"
                )
    schema, notes = normalize_schema(schema)
    problem = check_schema(schema)
    if problem:
        raise LLMSchemaError(f"the schema does not generate: {problem}")
    return schema, notes


def _default_client() -> Any:
    if find_spec("anthropic") is None:
        raise LLMUnavailableError(
            'the anthropic package is not installed (python -m pip install anthropic, '
            'or pip install -e ".[llm]")'
        )
    key = clean_api_key(os.environ.get("ANTHROPIC_API_KEY"))
    if not key:
        raise LLMUnavailableError("set the ANTHROPIC_API_KEY environment variable to use the LLM")
    if problem := key_problem(key):
        raise LLMUnavailableError(f"the ANTHROPIC_API_KEY {problem}")
    import anthropic

    return anthropic.Anthropic(api_key=key)


def explain_error(exc: Exception) -> str:
    """Turn an SDK error into what the user should do about it."""
    status = getattr(exc, "status_code", None)
    text = str(exc)
    low = text.lower()
    kind = type(exc).__name__.lower()
    hint = None
    if status == 401 or "authentication_error" in low:
        hint = (
            "The API key was rejected (401): it is invalid, revoked or copied wrongly. Create a "
            "new key at console.anthropic.com, set ANTHROPIC_API_KEY to the full key (no quotes) "
            "in the same window that starts tdc serve, and restart it. Run tdc llm-check to test"
        )
    elif "credit balance" in low:
        hint = (
            "The Anthropic account has no credit. Add some under Plans and Billing at "
            "console.anthropic.com"
        )
    elif status == 403 or "permission_error" in low:
        hint = "This key is not allowed to use that model or API (403)"
    elif status == 404 or "not_found" in low:
        hint = "The model was not found. Set TDC_LLM_MODEL to a model your account can use"
    elif status == 429 or "rate_limit" in low:
        hint = "Rate limit reached. Wait a minute and try again"
    elif "connection" in kind or "timeout" in kind:
        hint = "Could not reach api.anthropic.com. Check the internet connection or proxy"
    return f"{hint} ({text})" if hint else f"the LLM call failed: {text}"


def _complete(
    client: Any, model: str, system: str, messages: list[dict[str, str]], max_tokens: int = 4096
) -> str:
    try:
        response = client.messages.create(
            model=model, max_tokens=max_tokens, system=system, messages=messages
        )
    except Exception as exc:
        raise LLMUnavailableError(explain_error(exc)) from exc
    return "".join(
        block.text for block in response.content if getattr(block, "type", "") == "text"
    )


def check_connection(client: Any = None, model: str | None = None) -> tuple[bool, str]:
    """Send one tiny request to find out whether the key works (a fraction of a cent)."""
    status = llm_status()
    if client is None and not status["available"]:
        return False, f"The LLM is off: {status['reason']}."
    model = model or str(status["model"])
    try:
        client = client or _default_client()
        ask = [{"role": "user", "content": "Reply with the single word OK."}]
        _complete(client, model, "", ask, 16)
    except LLMError as exc:
        return False, str(exc)
    return True, f"The API key works ({model})."


def suggest_schema(
    description: str,
    *,
    client: Any = None,
    model: str | None = None,
    max_attempts: int = 2,
) -> tuple[SchemaSpec, list[str]]:
    """Ask the model for a schema. One repair round trip if the first answer is unusable."""
    if not description.strip():
        raise ValueError("describe the business first")
    client = client or _default_client()
    model = model or os.environ.get("TDC_LLM_MODEL", DEFAULT_MODEL)
    system, user = build_prompt(description)
    messages = [{"role": "user", "content": user}]
    last_error = "no answer"
    for _ in range(max_attempts):
        text = _complete(client, model, system, messages)
        try:
            return parse_schema(text)
        except LLMSchemaError as exc:
            last_error = str(exc)
            messages += [
                {"role": "assistant", "content": text},
                {
                    "role": "user",
                    "content": f"That schema was rejected: {last_error}. "
                    "Return the corrected JSON object only.",
                },
            ]
    raise LLMSchemaError(last_error)


KEYWORDS: dict[str, list[str]] = {
    "ecommerce": ["ecommerce", "e-commerce", "online store", "online shop", "shop", "store",
                  "retail", "cart", "product", "clothing", "fashion", "marketplace", "grocery",
                  "boutique", "flipkart", "amazon", "shopify", "merchant", "catalog", "inventory"],
    "food_delivery": ["food delivery", "food", "restaurant", "cafe", "swiggy", "zomato", "kitchen",
                      "biryani", "meal", "dish", "menu", "takeaway", "canteen"],
    "hospital": ["hospital", "clinic", "patient", "doctor", "medical", "health", "healthcare",
                 "pharmacy", "appointment", "diagnostic", "nurse", "lab", "dental"],
    "banking": ["bank", "loan", "fintech", "upi", "wallet", "credit", "savings", "payments",
                "transaction", "account", "insurance", "finance", "lending", "mortgage"],
    "hr": ["hr", "human resources", "employee", "payroll", "attendance", "staff", "hiring",
           "workforce", "recruitment", "leave", "salary"],
    "education": ["school", "college", "university", "student", "course", "education", "learning",
                  "tuition", "exam", "class", "academy", "institute", "teacher", "lms"],
    "logistics": ["logistics", "shipment", "warehouse", "courier", "fleet", "supply chain", "cargo",
                  "transport", "tracking", "freight", "truck", "parcel", "dispatch"],
}


class NoTemplateMatch(ValueError):
    """Nothing in the template library fits the description. Carries the templates to pick from."""

    def __init__(self, message: str, alternatives: list[str]) -> None:
        super().__init__(message)
        self.alternatives = alternatives


def _stem(word: str) -> str:
    for suffix in ("ies", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)] + ("y" if suffix == "ies" else "")
    return word


def _tokens(text: str) -> list[str]:
    return [_stem(w) for w in re.findall(r"[a-z0-9]+", text.lower())]


def rank_templates(description: str) -> list[tuple[str, int]]:
    """Templates that fit the description, best first, as (name, score). Matching ignores plurals
    and tolerates small typos (hospitel -> hospital); a phrase counts double a single word."""
    tokens = _tokens(description)
    joined = " " + " ".join(tokens) + " "
    ranked = []
    for name in templates.available():
        score = 0
        for word in KEYWORDS.get(name, []) + [name.replace("_", " ")]:
            stems = _tokens(word)
            if len(stems) > 1:
                score += 2 * (" " + " ".join(stems) + " " in joined)
            elif stems[0] in tokens:
                score += 1
            elif len(stems[0]) >= 5 and difflib.get_close_matches(stems[0], tokens, 1, 0.84):
                score += 1
        if score:
            ranked.append((name, score))
    return sorted(ranked, key=lambda item: -item[1])


def suggest_template(description: str) -> str | None:
    """Closest built-in template, or None when nothing matches."""
    ranked = rank_templates(description)
    return ranked[0][0] if ranked else None


def suggest(
    description: str,
    *,
    use_llm: bool = True,
    client: Any = None,
    model: str | None = None,
) -> Suggestion:
    """LLM schema when available, otherwise (or when it fails) the closest template."""
    if not description.strip():
        raise ValueError("describe the business first")
    notes: list[str] = []
    if use_llm and (client is not None or llm_available()):
        try:
            schema, fixes = suggest_schema(description, client=client, model=model)
            return Suggestion(schema, "llm", fixes)
        except LLMError as exc:
            notes.append(f"LLM suggestion failed ({exc}); showing the closest template instead.")
    elif use_llm:
        notes.append(
            f"No LLM configured: {llm_status()['reason']}. Showing the closest template instead."
        )
    ranked = rank_templates(description)
    if not ranked:
        raise NoTemplateMatch(
            "no template matches that description. Pick the nearest template, start from an "
            f"empty schema, or configure an LLM (templates: {', '.join(templates.available())}).",
            templates.available(),
        )
    name = ranked[0][0]
    notes.append(f"Closest template: {name}.")
    return Suggestion(
        templates.load_template(name), "template", notes, template=name,
        alternatives=[n for n, _ in ranked[1:4]],
    )
