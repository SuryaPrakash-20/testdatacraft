# Changelog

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
