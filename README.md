# TestDataCraft (TDC)

[![CI](https://github.com/SuryaPrakash-20/testdatacraft/actions/workflows/ci.yml/badge.svg)](https://github.com/SuryaPrakash-20/testdatacraft/actions/workflows/ci.yml)

Purpose-driven test data generator for ETL / data pipeline testing.

Pick *why* you need the data (demo, functional testing, pipeline testing, load testing)
and *how clean* it should be (clean, realistic, mixed). TestDataCraft generates matching
multi-table data and, for testing modes, a ground-truth manifest of what was injected.

## Status

Work in progress. Day 7: purpose profiles + schema drift pack.

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
python examples/demo.py
python examples/demo_quality.py
```

## Command line

```bash
tdc validate examples/ecommerce.yaml
tdc generate examples/ecommerce.yaml --mode mixed --format csv --seed 42 --out output
tdc generate examples/ecommerce.yaml -m realistic -f jsonl
tdc generate examples/ecommerce.yaml -f csv --delimiter "|" --encoding utf-8-sig --null-as NULL
```

One file per table plus `manifest.json` (what was injected) is written to the output folder.
Formats: `csv`, `json`, `jsonl`, `parquet` (needs `python -m pip install pyarrow`).
Parquet is typed, so a column with mixed types (dirty data) is written as strings.

## Purpose profiles

Pick *why* you need the data. Anything you pass explicitly (`--mode`, `--format`, `--scale`,
`--no-manifest`) overrides the profile.

| Profile | Quality | Rows | Format | Manifest | For |
|---|---|---|---|---|---|
| `demo` | clean | x1 | csv | no | demos, dashboards |
| `functional` | clean | x1 | csv | no | happy-path functional tests |
| `pipeline_testing` | mixed | x1 | csv | yes | ETL / ingestion pipeline tests |
| `load_testing` | clean | x100 | parquet (csv if pyarrow is missing) | no | volume / performance tests |

```bash
tdc profiles
tdc generate examples/ecommerce.yaml --profile pipeline_testing
tdc generate examples/ecommerce.yaml --profile load_testing --scale 20
```

`--scale` multiplies every table's row count and keeps parent/child cardinality satisfiable.

## Schema drift

`tdc drift` writes several batches of the same dataset where the schema changes from batch to
batch: columns added (at a random position), dropped, renamed, retyped (int to text, date to
epoch, bool to yes/no, ...) and reordered. Changes are cumulative, keys are never touched, and
`drift_manifest.json` records every change plus the expected schema of each batch.

```bash
tdc drift examples/ecommerce.yaml --batches 4 --out output
tdc drift examples/ecommerce.yaml --ops add,rename --ops-per-batch 3 --format jsonl
```

```
output/
  batch_001/  customers.csv ...   (baseline schema)
  batch_002/  ...                 (+ changes listed in drift_manifest.json)
  drift_manifest.json
```

## Docker

```bash
docker build -t testdatacraft .
docker run --rm testdatacraft --version

# bundled example schemas, output written to ./output
docker run --rm -v "$PWD:/data" testdatacraft \
  generate /opt/testdatacraft/examples/ecommerce.yaml --mode mixed --out /data/output

# your own schema from the current folder
docker run --rm -v "$PWD:/data" testdatacraft generate my_schema.yaml -f parquet
```

Or with compose: `docker compose run --rm tdc generate examples/ecommerce.yaml -m mixed`.
On Linux add `--user "$(id -u):$(id -g)"` so output files belong to you.

## Development

```bash
python -m pip install -e ".[dev]"
ruff check .
pytest --cov=testdatacraft --cov-report=term-missing
```

CI (`.github/workflows/ci.yml`) runs lint, the tests on Python 3.10, 3.12 and 3.14, and a
Docker build + smoke test on every push and pull request.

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
- [x] Exporters (CSV, JSON, JSONL, Parquet)
- [x] CLI (`tdc generate`, `tdc validate`)
- [x] Docker image + CI (lint, tests on Python 3.10/3.12/3.14, Docker smoke test)
- [x] Purpose profiles (`--profile`, `--scale`)
- [x] Schema drift pack (`tdc drift`)
- [ ] API, Streamlit UI
