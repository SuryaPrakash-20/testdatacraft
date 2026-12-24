# Changelog

## 0.2.0

- React web app (Vite, TypeScript) on a FastAPI backend: edit schemas, generate, preview,
  manifest, schema drift and YAML export. Table headings follow edited row and column counts
- `tdc serve` for the REST API (serves the built React app too)
- LLM schema suggestion from a plain-English description (`tdc suggest`, API and web app).
  The model only designs the schema; its answer is validated and repaired, with the closest
  built-in template as the fallback when no model is configured
- Streamlit app: table headings now follow edited row and column counts

## 0.1.0

First release.

- Multi-table generation with valid foreign keys and min/max children per parent
- Seeded, reproducible generators, including Indian-context ones
- Quality modes `clean`, `realistic` and `mixed` with a ground-truth manifest
- Exporters: CSV, JSON, JSONL, Parquet
- Purpose profiles and row scaling
- Schema drift batches with a drift manifest
- Seven domain templates and schema inference from column names or sample CSVs
- `tdc` command line, Streamlit web app, Docker image, GitHub Actions CI
