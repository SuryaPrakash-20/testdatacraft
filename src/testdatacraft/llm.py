"""Schema suggestion from a plain-English description.

The language model only designs the *schema* (tables, columns, generators, relationships).
All data is still produced by the normal seeded engine, so it stays reproducible and valid.
Everything the model returns is validated before use, and without an API key the description
is matched against the built-in templates instead.

Only the description text is sent to the model. No data and no sample files are sent.
"""

from __future__ import annotations

import json
import math
import os
import re
from dataclasses import dataclass, field
from importlib.util import find_spec
from typing import Any

from . import templates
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


def llm_available() -> bool:
    return find_spec("anthropic") is not None and bool(os.environ.get("ANTHROPIC_API_KEY"))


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
    for rel in fixed.relationships:
        parents = fixed.table(rel.parent_table).rows
        children = fixed.table(rel.child_table).rows
        low = math.floor(children / parents)
        high = math.ceil(children / parents)
        if rel.min_children > low:
            notes.append(f"{rel.parent_table} -> {rel.child_table}: min_children lowered to {low}")
            rel.min_children = low
        if rel.max_children < high:
            notes.append(f"{rel.parent_table} -> {rel.child_table}: max_children raised to {high}")
            rel.max_children = high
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
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise LLMUnavailableError("set the ANTHROPIC_API_KEY environment variable to use the LLM")
    import anthropic

    return anthropic.Anthropic()


def _complete(client: Any, model: str, system: str, messages: list[dict[str, str]]) -> str:
    try:
        response = client.messages.create(
            model=model, max_tokens=4096, system=system, messages=messages
        )
    except Exception as exc:
        raise LLMUnavailableError(f"the LLM call failed: {exc}") from exc
    return "".join(
        block.text for block in response.content if getattr(block, "type", "") == "text"
    )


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
    "ecommerce": ["ecommerce", "e-commerce", "online store", "shop", "store", "retail", "cart",
                  "product", "clothing", "fashion", "marketplace", "grocery"],
    "food_delivery": ["food delivery", "food", "restaurant", "cafe", "swiggy", "zomato",
                      "kitchen", "biryani", "meal", "dish"],
    "hospital": ["hospital", "clinic", "patient", "doctor", "medical", "health", "pharmacy",
                 "appointment", "diagnostic"],
    "banking": ["bank", "loan", "fintech", "upi", "wallet", "credit", "savings", "payments",
                "transaction"],
    "hr": ["hr", "human resources", "employee", "payroll", "attendance", "staff", "hiring",
           "workforce"],
    "education": ["school", "college", "university", "student", "course", "education",
                  "learning", "tuition", "exam", "class"],
    "logistics": ["logistics", "shipment", "warehouse", "courier", "fleet", "supply chain",
                  "cargo", "transport", "tracking", "freight"],
}


def suggest_template(description: str) -> str | None:
    """Closest built-in template by keyword score, or None when nothing matches."""
    text = description.lower()
    best, best_score = None, 0
    for name in templates.available():
        score = 0
        for word in KEYWORDS.get(name, []) + [name.replace("_", " ")]:
            if re.search(rf"(?<![a-z]){re.escape(word)}", text):
                score += 2 if " " in word else 1
        if score > best_score:
            best, best_score = name, score
    return best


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
            "No LLM configured (set ANTHROPIC_API_KEY and install anthropic), "
            "so the closest template is used."
        )
    name = suggest_template(description)
    if name is None:
        raise ValueError(
            "no template matches that description. Try more specific words "
            f"({', '.join(templates.available())}) or configure an LLM."
        )
    notes.append(f"Closest template: {name}.")
    return Suggestion(templates.load_template(name), "template", notes, template=name)
