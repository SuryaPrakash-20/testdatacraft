"""TestDataCraft web app (Streamlit). Start it with:  tdc ui"""

from __future__ import annotations

import json

import streamlit as st
import yaml

from testdatacraft import __version__, service, templates
from testdatacraft.drift import ALL_OPS
from testdatacraft.exporters import ExportOptions
from testdatacraft.profiles import PROFILES, resolve_settings, scale_schema
from testdatacraft.schema import ColumnType, SchemaSpec

MAX_UI_ROWS = 1_000_000
SOURCES = ["Template", "Upload schema YAML", "Infer from sample CSVs"]
MODES = ["clean", "realistic", "mixed"]

st.set_page_config(page_title="TestDataCraft", layout="wide")


def records(edited) -> list[dict]:
    return edited.to_dict("records") if hasattr(edited, "to_dict") else list(edited)


def pick_schema() -> tuple[str, SchemaSpec | None]:
    st.sidebar.header("1. Schema")
    source = st.sidebar.radio("Source", SOURCES, key="source")
    try:
        if source == SOURCES[0]:
            name = st.sidebar.selectbox("Template", templates.available(), key="template")
            return f"template:{name}", service.template_schema(name)
        if source == SOURCES[1]:
            upload = st.sidebar.file_uploader("Schema YAML", type=["yaml", "yml"], key="yaml_up")
            if upload is None:
                st.sidebar.info("Upload a schema file, or pick a template.")
                return "", None
            key = f"yaml:{upload.name}:{upload.size}"
            cached = st.session_state.get("_schema_cache")
            if cached and cached[0] == key:
                return key, cached[1]
            schema = service.load_uploaded_schema(upload.getvalue())
            st.session_state["_schema_cache"] = (key, schema)
            return key, schema
        files = st.sidebar.file_uploader(
            "Sample CSV files (one per table)", type=["csv"], accept_multiple_files=True,
            key="csv_up",
        )
        if not files:
            st.sidebar.info("Upload sample CSVs and the schema is guessed from them.")
            return "", None
        key = "csv:" + ",".join(f"{f.name}:{f.size}" for f in files)
        cached = st.session_state.get("_schema_cache")
        if cached and cached[0] == key:
            return key, cached[1]
        schema = service.infer_from_uploads([(f.name, f.getvalue()) for f in files])
        st.session_state["_schema_cache"] = (key, schema)
        return key, schema
    except (ValueError, yaml.YAMLError, UnicodeDecodeError) as exc:
        st.sidebar.error(str(exc))
        return "", None


def pick_settings() -> dict:
    st.sidebar.header("2. Purpose and quality")
    choice = st.sidebar.selectbox("Purpose profile", ["(none)", *PROFILES], key="profile")
    profile = None if choice == "(none)" else choice
    base = resolve_settings(profile)
    if profile:
        st.sidebar.caption(PROFILES[profile].description)
    formats = service.available_formats()
    mode = st.sidebar.selectbox(
        "Quality mode", MODES, index=MODES.index(base.mode), key=f"mode_{profile}"
    )
    scale = st.sidebar.number_input(
        "Row scale (x)", min_value=0.1, max_value=100.0, value=float(base.scale), step=0.5,
        key=f"scale_{profile}",
    )
    fmt = st.sidebar.selectbox(
        "File format",
        formats,
        index=formats.index(base.fmt) if base.fmt in formats else 0,
        key=f"fmt_{profile}",
    )
    manifest = st.sidebar.checkbox(
        "Write manifest.json", value=base.manifest, key=f"manifest_{profile}"
    )
    seed = st.sidebar.number_input("Seed", min_value=0, value=42, step=1, key="seed")
    with st.sidebar.expander("CSV options"):
        delimiter = st.text_input("Delimiter", ",", max_chars=1, key="delimiter")
        null_repr = st.text_input("Write nulls as", "", key="null_repr")
        encoding = st.selectbox("Encoding", ["utf-8", "utf-8-sig"], key="encoding")
    return {
        "profile": profile, "mode": mode, "scale": float(scale), "fmt": fmt,
        "manifest": manifest, "seed": int(seed),
        "options": ExportOptions(
            delimiter=delimiter or ",", null_repr=null_repr, encoding=encoding
        ),
    }


def edit_schema(schema: SchemaSpec, schema_key: str) -> tuple[SchemaSpec, list[str]]:
    """Per-table editors. Returns the edited schema and any validation errors."""
    edited, errors = schema, []
    type_options = [t.value for t in ColumnType]
    for i, table in enumerate(schema.tables):
        rows_key = f"rows_{schema_key}_{table.name}"
        editor_key = f"editor_{schema_key}_{table.name}"
        # The label is drawn before the widgets inside it run, so read their latest values from
        # session state; otherwise it would keep showing the original row and column counts.
        live_rows = int(st.session_state.get(rows_key, table.rows))
        changes = st.session_state.get(editor_key) or {}
        live_columns = (
            len(table.columns)
            + len(changes.get("added_rows", []))
            - len(changes.get("deleted_rows", []))
        )
        title = f"{table.name}  ({live_rows:,} rows, {live_columns} columns)"
        with st.expander(title, expanded=i == 0):
            rows = st.number_input(
                "Rows", min_value=1, max_value=5_000_000, value=table.rows, step=1,
                key=rows_key,
            )
            grid = st.data_editor(
                service.table_to_editor_rows(table),
                num_rows="dynamic",
                key=editor_key,
                column_config={
                    "name": st.column_config.TextColumn("name", required=True),
                    "type": st.column_config.SelectboxColumn(
                        "type", options=type_options, required=True
                    ),
                    "generator": st.column_config.TextColumn(
                        "generator", help="Leave empty for the default of the type."
                    ),
                    "params": st.column_config.TextColumn(
                        "params (JSON)", help='e.g. {"min": 1, "max": 100}'
                    ),
                    "primary_key": st.column_config.CheckboxColumn("pk"),
                    "unique": st.column_config.CheckboxColumn("unique"),
                    "nullable": st.column_config.CheckboxColumn("nullable"),
                    "null_pct": st.column_config.NumberColumn("null %", min_value=0, max_value=100),
                    "dirty_pct": st.column_config.NumberColumn(
                        "dirty %", min_value=0, max_value=100
                    ),
                },
            )
            try:
                columns = service.editor_rows_to_columns(records(grid))
                edited = service.with_edited_table(edited, table.name, int(rows), columns)
            except ValueError as exc:
                errors.append(f"{table.name}: {exc}")
                st.error(str(exc))
    if edited.relationships:
        st.caption(
            "Relationships: "
            + "; ".join(
                f"{r.parent_table}.{r.parent_column} -> {r.child_table}.{r.child_column} "
                f"({r.min_children} to {r.max_children} children)"
                for r in edited.relationships
            )
        )
    return edited, errors


def show_result(result: service.GenerationResult, bundle: dict) -> None:
    data, man = result.data, result.manifest
    cols = st.columns(len(data))
    for col, (name, table) in zip(cols, data.items(), strict=True):
        col.metric(name, f"{table.n_rows:,} rows")
    if man.events or man.duplicates:
        st.caption(
            f"Injected: {len(man.events)} cell changes and {len(man.duplicates)} duplicate rows "
            f"(mode: {result.settings.mode})."
        )
    for warning in bundle["warnings"]:
        st.warning(warning)
    st.download_button(
        "Download all files (zip)",
        bundle["zip"],
        file_name=f"{result.schema.name}_{result.settings.mode}.zip",
        mime="application/zip",
        key="download_data",
    )
    tabs = st.tabs(list(data))
    for tab, table in zip(tabs, data.values(), strict=True):
        with tab:
            st.dataframe(service.display_columns(table, 20))
            st.caption(f"first 20 of {table.n_rows:,} rows")


def show_manifest(result: service.GenerationResult) -> None:
    man = result.manifest
    if not (man.events or man.duplicates):
        st.info("Nothing was injected. Use the realistic or mixed mode (or the pipeline_testing "
                "profile) to get nulls, dirty values, outliers and duplicates with a manifest.")
        return
    st.subheader("What was injected")
    st.json(man.summary(), expanded=False)
    events = [
        {"table": e.table, "row": e.row, "column": e.column, "layer": e.layer, "kind": e.kind,
         "original": str(e.original), "value": str(e.value)}
        for e in man.events[:2000]
    ]
    st.dataframe(events)
    if len(man.events) > 2000:
        st.caption("showing the first 2000 events; the downloaded manifest has all of them")
    st.download_button(
        "Download manifest.json", man.to_json(), file_name="manifest.json",
        mime="application/json", key="download_manifest",
    )


def drift_tab(schema: SchemaSpec, settings: dict, ready: bool) -> None:
    st.write(
        "Generate several batches of the same dataset where the schema changes from batch to "
        "batch (columns added, dropped, renamed, retyped, reordered). Keys are never touched."
    )
    left, right = st.columns(2)
    batches = left.slider("Batches", 2, 8, 4, key="drift_batches")
    per_batch = right.slider("Changes per batch", 0, 5, 2, key="drift_ops")
    ops = st.multiselect("Allowed changes", list(ALL_OPS), default=list(ALL_OPS), key="drift_kinds")
    if st.button("Generate drift batches", disabled=not ready or not ops, key="drift_go"):
        try:
            payload, warnings = service.build_drift_zip(
                schema, batches=batches, ops_per_batch=per_batch, enabled=tuple(ops),
                seed=settings["seed"], fmt=settings["fmt"],
            )
            st.session_state["drift"] = (payload, warnings)
        except (ValueError, KeyError) as exc:
            st.error(str(exc))
    if "drift" in st.session_state:
        payload, warnings = st.session_state["drift"]
        for warning in warnings:
            st.warning(warning)
        st.success("Drift batches ready. drift_manifest.json lists every change per batch.")
        st.download_button(
            "Download drift batches (zip)", payload, file_name=f"{schema.name}_drift.zip",
            mime="application/zip", key="download_drift",
        )


def main() -> None:
    st.title("TestDataCraft")
    st.caption(f"Purpose-driven test data for ETL and pipeline testing, v{__version__}")

    schema_key, schema = pick_schema()
    settings = pick_settings()
    if schema is None:
        st.info("Choose a schema in the sidebar to start: a built-in template, your own YAML "
                "file, or sample CSVs to infer one from.")
        st.stop()

    tab_schema, tab_data, tab_manifest, tab_drift, tab_yaml = st.tabs(
        ["Schema", "Data", "Manifest", "Schema drift", "YAML"]
    )
    with tab_schema:
        st.write("Edit columns, change row counts, add or remove columns. Changes apply to the "
                 "next generation.")
        edited, errors = edit_schema(schema, schema_key)
        problem = None if errors else service.check_schema(edited)
        if problem:
            st.error(problem)
    ready = not errors and not problem

    scaled_rows = (
        service.total_rows(scale_schema(edited, settings["scale"])) if ready else 0
    )
    too_big = scaled_rows > MAX_UI_ROWS
    if too_big:
        st.sidebar.error(f"{scaled_rows:,} rows is too many for the web app. Use the tdc command.")
    elif scaled_rows > 300_000:
        st.sidebar.warning(f"{scaled_rows:,} rows will take a while.")
    st.sidebar.header("3. Generate")
    clicked = st.sidebar.button(
        "Generate data", type="primary", disabled=not ready or too_big, key="generate"
    )

    fingerprint = json.dumps(
        [service.schema_yaml(edited), settings["profile"], settings["mode"], settings["fmt"],
         settings["scale"], settings["manifest"], settings["seed"],
         settings["options"].delimiter, settings["options"].null_repr,
         settings["options"].encoding],
    )
    if clicked:
        try:
            result = service.run_generation(
                edited, profile=settings["profile"], mode=settings["mode"], fmt=settings["fmt"],
                scale=settings["scale"], manifest=settings["manifest"], seed=settings["seed"],
            )
            payload, warnings = service.build_zip(result, settings["fmt"], settings["options"])
            st.session_state["result"] = (
                fingerprint, result, {"zip": payload, "warnings": warnings},
            )
        except (ValueError, KeyError) as exc:
            st.session_state.pop("result", None)
            st.sidebar.error(str(exc))

    saved = st.session_state.get("result")
    current = saved if saved and saved[0] == fingerprint else None
    with tab_data:
        if current:
            show_result(current[1], current[2])
        elif saved:
            st.info("Settings or schema changed since the last run. Click Generate data again.")
        else:
            st.info("Click Generate data in the sidebar.")
    with tab_manifest:
        if current:
            show_manifest(current[1])
        else:
            st.info("Generate data first.")
    with tab_drift:
        drift_tab(edited, settings, ready)
    with tab_yaml:
        text = service.schema_yaml(edited)
        st.code(text, language="yaml")
        st.download_button(
            "Download schema.yaml", text, file_name="schema.yaml", mime="text/yaml",
            key="download_schema",
        )


main()
