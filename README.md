# TestDataCraft (TDC)

Purpose-driven test data generator for ETL / data pipeline testing.

Pick *why* you need the data (demo, functional testing, pipeline testing, load testing)
and *how clean* it should be (clean, realistic, mixed). TestDataCraft generates matching
multi-table data and, for testing modes, a ground-truth manifest of what was injected.

## Status

Work in progress. Day 3: multi-table generation with foreign keys.

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
python examples/demo.py
```

## Roadmap

- [x] Schema models (tables, columns, relationships)
- [x] Dependency graph + generation order
- [x] Column generators (Faker en_IN)
- [x] Multi-table generation with valid foreign keys + integrity check
- [ ] Quality layers (nulls, dirty, duplicates, outliers)
- [ ] Exporters (CSV, JSON, Parquet)
- [ ] CLI, purpose profiles, manifest
- [ ] Schema drift pack, API, Streamlit UI
