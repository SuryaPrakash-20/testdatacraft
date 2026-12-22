# TestDataCraft (TDC)

Purpose-driven test data generator for ETL / data pipeline testing.

Pick *why* you need the data (demo, functional testing, pipeline testing, load testing)
and *how clean* it should be (clean, realistic, mixed). TestDataCraft generates matching
multi-table data and, for testing modes, a ground-truth manifest of what was injected.

## Status

Work in progress. Day 4: quality layers (nulls, dirty data, outliers, duplicates) + manifest.

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
python examples/demo.py
python examples/demo_quality.py
```

## Quality modes

| Mode | What happens |
|---|---|
| `clean` | Fully valid data. Nothing is broken. |
| `realistic` | Only the nulls declared in the schema (`nullable` + `null_pct`). |
| `mixed` | Nulls, dirty formats / mixed types, outliers and duplicate rows, plus a manifest of every change. |
| `custom` | Your own `QualityConfig`. |

Primary keys, parent keys and foreign keys are never corrupted, so joins keep working.

## Roadmap

- [x] Schema models (tables, columns, relationships)
- [x] Dependency graph + generation order
- [x] Column generators (Faker en_IN)
- [x] Multi-table generation with valid foreign keys + integrity check
- [x] Quality layers (nulls, dirty, duplicates, outliers) + ground-truth manifest
- [ ] Exporters (CSV, JSON, Parquet)
- [ ] CLI, purpose profiles
- [ ] Schema drift pack, API, Streamlit UI
