"""REST API for the web front end. Start it with:  tdc serve

Stateless: every request carries the schema it works on, and generation is seeded, so the same
request always gives the same data. There is no login, so keep it on localhost.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any, Literal

import yaml
from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import __version__, llm, service, templates
from .drift import ALL_OPS, parse_ops, run_drift
from .engine import GeneratedTable
from .exporters import ExportOptions
from .generators import GENERATORS
from .infer import describe_schema
from .profiles import PROFILES, scale_schema
from .schema import ColumnType, SchemaSpec

MAX_TOTAL_ROWS = 1_000_000
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_EVENTS = 500
QualityMode = Literal["clean", "realistic", "mixed"]


# ---------------------------------------------------------------- request models


class SchemaBody(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    spec: dict[str, Any] = Field(alias="schema")


class GenerateBody(SchemaBody):
    profile: str | None = None
    mode: QualityMode | None = None
    format: str | None = None
    scale: float | None = Field(default=None, gt=0, le=100)
    manifest: bool | None = None
    seed: int = Field(default=42, ge=0)
    preview_rows: int = Field(default=20, ge=1, le=200)
    csv_delimiter: str = Field(default=",", min_length=1, max_length=1)
    csv_null: str = ""
    csv_encoding: Literal["utf-8", "utf-8-sig"] = "utf-8"


class DriftBody(SchemaBody):
    batches: int = Field(default=4, ge=1, le=12)
    ops_per_batch: int = Field(default=2, ge=0, le=6)
    ops: list[str] = Field(default_factory=lambda: list(ALL_OPS))
    seed: int = Field(default=42, ge=0)
    format: str = "csv"


class YamlBody(BaseModel):
    yaml_text: str = Field(alias="yaml", max_length=500_000)
    model_config = ConfigDict(populate_by_name=True)


class SuggestBody(BaseModel):
    description: str = Field(min_length=1, max_length=2000)
    use_llm: bool = True


# ---------------------------------------------------------------- helpers


class ResultCache:
    """The last few generated results, so the browser can page through rows without
    regenerating. Bounded by total rows; the least recently used result goes first."""

    def __init__(self, max_rows: int = 1_500_000) -> None:
        self.max_rows = max_rows
        self._items: OrderedDict[str, service.GenerationResult] = OrderedDict()
        self._lock = threading.Lock()

    @staticmethod
    def _size(result: service.GenerationResult) -> int:
        return sum(t.n_rows for t in result.data.values())

    def get(self, key: str) -> service.GenerationResult | None:
        with self._lock:
            result = self._items.get(key)
            if result is not None:
                self._items.move_to_end(key)
            return result

    def put(self, key: str, result: service.GenerationResult) -> None:
        with self._lock:
            self._items[key] = result
            self._items.move_to_end(key)
            while len(self._items) > 1 and self._total() > self.max_rows:
                self._items.popitem(last=False)

    def _total(self) -> int:
        return sum(self._size(r) for r in self._items.values())


def result_key(body: GenerateBody) -> str:
    """Same schema + settings that decide the data -> same key (output format does not)."""
    payload = json.dumps(
        [body.spec, body.profile, body.mode, body.scale, body.seed], sort_keys=True, default=str
    )
    return hashlib.sha256(payload.encode()).hexdigest()[:24]


def _label(raw: dict[str, Any], loc: tuple[Any, ...]) -> dict[str, Any]:
    """Translate a pydantic error location like tables.1.columns.2.null_pct into names."""
    table = column = field = relationship = None
    node: Any = raw
    i = 0
    while i < len(loc):
        part = loc[i]
        following = loc[i + 1] if i + 1 < len(loc) else None
        if part == "relationships" and isinstance(following, int):
            relationship = following
            i += 2
            continue
        if part in ("tables", "columns") and isinstance(following, int):
            try:
                node = node[part][following]
            except (KeyError, IndexError, TypeError):
                node = None
            name = node.get("name") if isinstance(node, dict) else None
            if part == "tables":
                table = name
            else:
                column = name
            i += 2
            continue
        if not isinstance(part, int):
            field = str(part)
        i += 1
    return {"table": table, "column": column, "field": field, "relationship": relationship}


def friendly_errors(raw: dict[str, Any], exc: ValidationError) -> list[dict[str, Any]]:
    out = []
    for err in exc.errors():
        where = _label(raw, tuple(err["loc"]))
        out.append(
            {**where, "fix": None, "message": str(err["msg"]).removeprefix("Value error, ")}
        )
    return out


def parse_schema(raw: dict[str, Any]) -> SchemaSpec:
    try:
        return SchemaSpec.model_validate(raw)
    except ValidationError as exc:
        raise HTTPException(422, detail={"errors": friendly_errors(raw, exc)}) from None


def _template_choices(names: list[str]) -> list[dict[str, str]]:
    return [{"name": n, "description": templates.load_template(n).description} for n in names]


def _rows(table: GeneratedTable, n: int) -> list[dict[str, Any]]:
    cols = service.display_columns(table, n)
    names = list(cols)
    count = len(cols[names[0]]) if names else 0
    return [{name: cols[name][i] for name in names} for i in range(count)]


def _check_size(schema: SchemaSpec, scale: float | None) -> None:
    rows = service.total_rows(scale_schema(schema, scale) if scale else schema)
    if rows > MAX_TOTAL_ROWS:
        raise HTTPException(
            413, detail=f"{rows:,} rows is more than the web app allows ({MAX_TOTAL_ROWS:,}). "
            "Use the tdc command for larger volumes."
        )


def _options(body: GenerateBody) -> ExportOptions:
    return ExportOptions(
        delimiter=body.csv_delimiter, null_repr=body.csv_null, encoding=body.csv_encoding
    )


def _run(
    body: GenerateBody, cache: ResultCache
) -> tuple[service.GenerationResult, SchemaSpec, str]:
    schema = parse_schema(body.spec)
    scale = body.scale
    if scale is None and body.profile in PROFILES:
        scale = PROFILES[body.profile].scale
    _check_size(schema, scale)
    key = result_key(body)
    result = cache.get(key)
    if result is None:
        result = service.run_generation(
            schema, profile=body.profile, mode=body.mode, fmt=body.format, scale=body.scale,
            manifest=body.manifest, seed=body.seed,
        )
        cache.put(key, result)
    return result, schema, key


def _zip_response(payload: bytes, filename: str, warnings: list[str]) -> Response:
    return Response(
        payload,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Warnings": " | ".join(warnings)[:1000],
        },
    )


# ---------------------------------------------------------------- app


def create_app(web_dir: Path | None = None, cache_rows: int = 1_500_000) -> FastAPI:
    cache = ResultCache(cache_rows)
    app = FastAPI(title="TestDataCraft API", version=__version__)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition", "X-Warnings"],
    )

    @app.exception_handler(ValueError)
    async def value_error(_: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(llm.LLMError)
    async def llm_error(_: Request, exc: llm.LLMError) -> JSONResponse:
        return JSONResponse(status_code=502, content={"detail": str(exc)})

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/api/meta")
    def meta() -> dict[str, Any]:
        return {
            "version": __version__,
            "templates": [
                {"name": name, "description": spec.description, "tables": len(spec.tables)}
                for name in templates.available()
                for spec in [templates.load_template(name)]
            ],
            "profiles": [p.model_dump() for p in PROFILES.values()],
            "formats": service.available_formats(),
            "quality_modes": ["clean", "realistic", "mixed"],
            "column_types": [t.value for t in ColumnType],
            "generators": [
                {"name": name, "help": llm.GENERATOR_HELP.get(name, "")} for name in GENERATORS
            ],
            "drift_ops": list(ALL_OPS),
            "llm": llm.llm_status(),
            "limits": {"max_total_rows": MAX_TOTAL_ROWS, "max_upload_bytes": MAX_UPLOAD_BYTES},
        }

    @app.get("/api/templates/{name}")
    def template(name: str) -> dict[str, Any]:
        if name not in templates.available():
            raise HTTPException(404, detail=f"unknown template '{name}'")
        return templates.load_template(name).model_dump(mode="json")

    @app.post("/api/schema/check")
    def check(body: SchemaBody) -> dict[str, Any]:
        try:
            schema = SchemaSpec.model_validate(body.spec)
        except ValidationError as exc:
            return {"valid": False, "errors": friendly_errors(body.spec, exc), "total_rows": 0}
        errors = [
            {"table": None, "column": None, "field": None, **issue}
            for issue in service.check_schema_issues(schema)
        ]
        return {"valid": not errors, "errors": errors, "total_rows": service.total_rows(schema)}

    @app.post("/api/schema/yaml")
    def to_yaml(body: SchemaBody) -> dict[str, str]:
        return {"yaml": service.schema_yaml(parse_schema(body.spec))}

    @app.post("/api/schema/from-yaml")
    def from_yaml(body: YamlBody) -> dict[str, Any]:
        try:
            schema = service.load_uploaded_schema(body.yaml_text.encode("utf-8"))
        except yaml.YAMLError as exc:
            raise HTTPException(400, detail=f"not valid YAML: {exc}") from None
        return schema.model_dump(mode="json")

    @app.post("/api/schema/infer")
    async def infer(files: list[UploadFile] = File(...)) -> dict[str, Any]:  # noqa: B008
        uploads = []
        for upload in files:
            content = await upload.read()
            if len(content) > MAX_UPLOAD_BYTES:
                raise HTTPException(413, detail=f"{upload.filename} is larger than 20 MB")
            uploads.append((upload.filename or "table.csv", content))
        schema = service.infer_from_uploads(uploads)
        return {"schema": schema.model_dump(mode="json"), "summary": describe_schema(schema)}

    @app.post("/api/llm/check")
    def llm_check() -> dict[str, Any]:
        ok, message = llm.check_connection()
        return {"ok": ok, "message": message}

    @app.post("/api/schema/suggest")
    def suggest(body: SuggestBody) -> dict[str, Any]:
        try:
            result = llm.suggest(body.description, use_llm=body.use_llm)
        except llm.NoTemplateMatch as exc:
            return {
                "schema": None, "source": "none", "template": None,
                "notes": [str(exc), f"LLM status: {llm.llm_status()['reason'] or 'available'}"],
                "alternatives": _template_choices(exc.alternatives),
            }
        return {
            "schema": result.schema.model_dump(mode="json"),
            "source": result.source,
            "template": result.template,
            "notes": result.notes,
            "alternatives": _template_choices(result.alternatives),
        }

    @app.post("/api/generate")
    def generate(body: GenerateBody) -> dict[str, Any]:
        result, _, key = _run(body, cache)
        manifest = result.manifest
        return {
            "result_id": key,
            "settings": {
                "profile": result.settings.profile, "mode": result.settings.mode,
                "format": result.settings.fmt, "scale": result.settings.scale,
                "manifest": result.settings.manifest, "seed": body.seed,
            },
            "tables": [
                {
                    "name": name,
                    "rows": table.n_rows,
                    "columns": list(table.columns),
                    "preview": _rows(table, body.preview_rows),
                }
                for name, table in result.data.items()
            ],
            "injected": {"cell_changes": len(manifest.events),
                         "duplicate_rows": len(manifest.duplicates)},
            "manifest_summary": manifest.summary(),
            "events": [
                {"table": e.table, "row": e.row, "column": e.column, "layer": e.layer,
                 "kind": e.kind, "original": str(e.original), "value": str(e.value)}
                for e in manifest.events[:MAX_EVENTS]
            ],
            "events_truncated": len(manifest.events) > MAX_EVENTS,
        }

    @app.get("/api/rows")
    def rows(
        result_id: str,
        table: str,
        offset: int = Query(0, ge=0),
        limit: int = Query(20, ge=1, le=500),
    ) -> dict[str, Any]:
        result = cache.get(result_id)
        if result is None:
            raise HTTPException(404, detail="that result is no longer available, generate again")
        if table not in result.data:
            raise HTTPException(400, detail=f"unknown table '{table}'")
        data = result.data[table]
        sliced = GeneratedTable(
            table, {name: values[offset : offset + limit] for name, values in data.columns.items()}
        )
        return {
            "table": table, "offset": offset, "limit": limit, "total": data.n_rows,
            "columns": list(data.columns), "rows": _rows(sliced, limit),
        }

    @app.post("/api/download")
    def download(body: GenerateBody) -> Response:
        result, schema, _ = _run(body, cache)
        payload, warnings = service.build_zip(result, result.settings.fmt, _options(body))
        return _zip_response(payload, f"{schema.name}_{result.settings.mode}.zip", warnings)

    def _drift_args(body: DriftBody) -> tuple[SchemaSpec, tuple[str, ...]]:
        return parse_schema(body.spec), parse_ops(",".join(body.ops) or "all")

    @app.post("/api/drift/preview")
    def drift_preview(body: DriftBody) -> dict[str, Any]:
        schema, ops = _drift_args(body)
        small = scale_schema(schema, 0.02)  # the plan depends on columns, not on row counts
        batches = run_drift(
            small, batches=body.batches, seed=body.seed, ops_per_batch=body.ops_per_batch,
            enabled=ops,
        )
        return {
            "batches": [
                {"batch": b.index, "name": b.name, "changes": b.changes,
                 "schema": b.schema_snapshot()}
                for b in batches
            ]
        }

    @app.post("/api/drift/download")
    def drift_download(body: DriftBody) -> Response:
        schema, ops = _drift_args(body)
        _check_size(schema, None)
        payload, warnings = service.build_drift_zip(
            schema, batches=body.batches, ops_per_batch=body.ops_per_batch, enabled=ops,
            seed=body.seed, fmt=body.format,
        )
        return _zip_response(payload, f"{schema.name}_drift.zip", warnings)

    if web_dir is None:
        env = os.environ.get("TDC_WEB_DIST")
        web_dir = Path(env) if env else Path(__file__).resolve().parents[2] / "web" / "dist"
    if (web_dir / "index.html").is_file():
        app.mount("/", StaticFiles(directory=web_dir, html=True), name="web")
    return app


app = create_app()
