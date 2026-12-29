# TestDataCraft

[![CI](https://github.com/SuryaPrakash-20/testdatacraft/actions/workflows/ci.yml/badge.svg)](https://github.com/SuryaPrakash-20/testdatacraft/actions/workflows/ci.yml)

Test data for ETL and data ingestion pipelines, generated for a **purpose**: clean data for a
demo, dirty data for a pipeline test, a pile of rows for a load test, or a schema that changes
batch after batch. It generates **multi-table data with valid foreign keys**, can break it on
purpose, and writes a **manifest of exactly what it broke**, so a pipeline's output can be
checked against ground truth.

## Why

Faker gives you values and tools like Mockaroo give you a table. Testing a pipeline needs more:
related tables that join, the same bad data every run, and a way to know whether the pipeline
handled the 40 null phone numbers and the 3 duplicate rows that were injected.

- **Related tables.** Parents first, foreign keys always valid, with min/max children per parent.
- **Purpose-driven.** Profiles (`demo`, `functional`, `pipeline_testing`, `load_testing`) pick the
  quality mode, volume, format and manifest for you.
- **Dirty on purpose, with ground truth.** Nulls, wrong formats, mixed types in one column,
  outliers and duplicate rows, every one recorded in `manifest.json`.
- **Schema drift.** Batches where columns are added, dropped, renamed, retyped and reordered.
- **Reproducible.** Same seed, same data, byte for byte.
- **No schema to write.** Seven domain templates, or infer a schema from sample CSVs.

## Quick start

```bash
git clone https://github.com/SuryaPrakash-20/testdatacraft.git
cd testdatacraft
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"

tdc generate hospital --profile pipeline_testing
```

That writes one CSV per table plus `manifest.json` to `./output`. Python 3.10 or newer.
Optional extras: `.[parquet]` for Parquet files, `.[api]` for the web app, `.[llm]` for LLM schema suggestion.

## How it works

```mermaid
flowchart LR
    S["Schema<br/>template, YAML or inferred from CSV"] --> G["Dependency graph<br/>parents first"]
    G --> C["Column generators<br/>seeded per column"]
    C --> F["Foreign keys<br/>min and max children"]
    F --> Q["Quality layers<br/>outliers, dirty, nulls, duplicates"]
    Q --> E["Exporters<br/>CSV, JSON, JSONL, Parquet"]
    Q --> M["Manifest<br/>ground truth"]
    F --> D["Schema drift<br/>add, drop, rename, retype, reorder"]
    D --> E
```

1. The schema says which tables, columns, generators and relationships exist.
2. Tables are generated parents first. Each column has its own seed, so editing one column
   never reshuffles another.
3. Foreign keys are assigned from the parent's real keys, so every child row has a parent and
   every parent has between `min_children` and `max_children` children.
4. Quality layers corrupt a copy of the clean data and record every change.
   Primary keys, parent keys and foreign keys are never touched, so joins keep working.
5. Exporters write one file per table.

## Command line

```bash
tdc templates                                          # list the built-in schemas
tdc generate hospital --profile pipeline_testing       # data + manifest.json
tdc generate hospital --profile demo --format jsonl
tdc generate my_schema.yaml --mode mixed --seed 7 --out out
tdc validate my_schema.yaml                            # check a schema without generating
tdc drift banking --batches 4                          # schema drift batches
tdc infer customers.csv orders.csv -o schema.yaml      # guess a schema from samples
tdc suggest "online clothing store in Chennai"         # schema from a description (LLM or template)
tdc llm-check                                         # test the LLM setup and API key
tdc init hospital -o hospital.yaml                     # copy a template to edit
tdc profiles                                           # list purpose profiles
tdc serve                                              # REST API + React web app
```

Anywhere a schema file is expected you can also give a template name.

### Purpose profiles

| Profile | Quality | Rows | Format | Manifest | For |
|---|---|---|---|---|---|
| `demo` | clean | x1 | csv | no | demos, dashboards |
| `functional` | clean | x1 | csv | no | happy-path functional tests |
| `pipeline_testing` | mixed | x1 | csv | yes | ETL and ingestion pipeline tests |
| `load_testing` | clean | x100 | parquet (csv without pyarrow) | no | volume tests |

Anything you pass explicitly (`--mode`, `--format`, `--scale`, `--no-manifest`) overrides the profile.

### Quality modes

| Mode | What happens |
|---|---|
| `clean` | Fully valid data. Nothing is broken. |
| `realistic` | Only the nulls declared in the schema (`nullable` and `null_pct`). |
| `mixed` | Nulls, dirty values, outliers and duplicate rows, plus a manifest of every change. |

Dirty values are typed to the column: a phone loses its country code, a date becomes
`31/01/2026`, an int becomes the text `"7"`, a flag becomes `"yes"`. A column can therefore hold
mixed types, which is exactly what breaks pipelines.

### Schema drift

`tdc drift` writes `batch_001/`, `batch_002/`, ... Changes are cumulative and
`drift_manifest.json` lists every change plus the expected schema of each batch.
Reordered columns catch pipelines that read CSVs by position.

```bash
tdc drift banking --batches 4 --ops add,rename,type --ops-per-batch 3
```

### Schema inference

```bash
tdc infer -t "customers=customer_id,full_name,email,city" \
          -t "orders=order_id,customer_id,order_date,total_amount" -o schema.yaml
```

Rule based, no AI: column names pick generators, sample values decide types, ranges, enums and
null rates, and keys are found by naming (`orders.customer_id` links to `customers`). It prints
what it guessed and writes YAML for you to review. Sample files are only read locally.

### Schema from a description (optional LLM)

```bash
tdc suggest "online clothing store in Chennai" -o schema.yaml
```

With an API key the language model designs the schema (tables, columns, generators,
relationships). It never produces data: the seeded engine does, so output stays valid and
reproducible. The answer is validated, row counts and cardinalities are corrected, and one
repair attempt is made if it is unusable. Without a key, or if the model fails, the closest
built-in template is used instead (matching ignores plurals and small typos). If nothing fits,
the web app lists the templates to pick from and offers an empty schema to build by hand, so
it is never a dead end.

```bash
python -m pip install -e ".[llm]"
export ANTHROPIC_API_KEY=...        # Windows PowerShell: $env:ANTHROPIC_API_KEY = "..."
export TDC_LLM_MODEL=...            # optional, to choose another model
```

Only the description text is sent to the model. No generated data and no sample files are sent.

If a suggestion says `No LLM configured`, that is not an error: it names what is missing and
shows the closest template instead. The web app shows the same reason under "Describe". On
Windows set the key in the same PowerShell window that starts the server, then restart it:

```powershell
python -m pip install anthropic
$env:ANTHROPIC_API_KEY = "sk-ant-..."
tdc serve
```

Use `setx ANTHROPIC_API_KEY "sk-ant-..."` instead to keep it for new terminals. API usage is
billed separately from a Claude chat subscription.

Run `tdc llm-check` (or press **Test LLM connection** in the web app) to test the setup; it never
prints the key. If you see **401 invalid
x-api-key** the key reached Anthropic but was rejected. The usual causes:

- the placeholder (`sk-ant-...`) was pasted instead of a real key, or the key was cut short
- a key from the wrong place: it must be an API key from console.anthropic.com (a Claude chat
  subscription has no API key)
- the key was deleted or revoked: create a new one
- the variable was set in a different window than the one running `tdc serve`, or the server was
  not restarted after setting it

Quote marks and spaces around the key are ignored. A key without credit gives a different
error (add credit under Plans and Billing).

### Web app (React and FastAPI)

```bash
python -m pip install -e ".[api]"
cd web && npm install && npm run build && cd ..
tdc serve                     # open http://127.0.0.1:8000
```

Every API request carries the schema; the server only keeps the last few generated results in
memory (bounded by total rows) so the Data tab can page through them. `tdc serve` also serves
the built React app. The app has a template picker, a "describe your business" box, YAML and
sample-CSV import, an editable schema grid whose table headings follow your row and column
edits, live validation with errors shown on the right table and column, generate with a
paginated preview of every table (page size, first/last, go to page; row numbers match the
manifest), the manifest, schema drift batches and YAML export.

Tables and relationships are editable too: add, rename or delete a table, add or remove a
relationship (removing one turns its foreign key column into an ordinary column), and when
changed row counts break a relationship's min or max children the error shows a **Fix** button
(or **Fix row limits automatically**) that widens the limit just enough.

For frontend work run the API (`tdc serve`) and the dev server (`cd web && npm run dev`,
proxies `/api`). The API has no login, so keep it on localhost.

### Docker

```bash
docker build -t testdatacraft .
docker run --rm -v "$PWD:/data" testdatacraft generate hospital --profile pipeline_testing --out /data/output
```

## Use it in a pipeline test

```python
from testdatacraft import apply_quality, generate, templates

schema = templates.load_template("hospital")
clean = generate(schema, seed=42)                              # valid, joinable data
data, manifest = apply_quality(schema, clean, "mixed", seed=42)

rows = schema.table("patients").rows
injected = manifest.count(table="patients", column="phone", layer="null")
present = sum(v is None for v in data["patients"].columns["phone"][:rows])
assert injected == present                       # the manifest is the ground truth

print(manifest.summary()["patients"]["columns"]["phone"])
```

Feed the exported files to your pipeline, then assert that its output accounts for every
change in `manifest.json` (nulls handled, duplicates removed, bad formats quarantined).

Real output of `mixed` mode on the `hospital` template (seed 42):

```
patients[107].age         outlier/extreme_high   23 -> 3800
patients[195].age         outlier/negative       33 -> -34
patients[79].full_name    dirty/na_text          'Damini Wali' -> 'N/A'
patients[185].full_name   dirty/padded           'Aryan Nadig' -> '  Aryan Nadig '
patients[18].full_name    dirty/lower            'Megha Parsa' -> 'megha parsa'
```

## Performance

`python benchmarks/run_benchmarks.py` on the `ecommerce` template (4 tables, seed 42), measured
on a small 4-vCPU Linux machine with Python 3.12. Yours will differ.

| Scale | Rows | Generate | Mixed layers | Write CSV | Write JSONL | Peak memory |
|---|---|---|---|---|---|---|
| x1 | 3,450 | 0.04 s | 0.02 s | 0.01 s | 0.01 s | 36 MB |
| x10 | 34,500 | 0.13 s | 0.04 s | 0.08 s | 0.13 s | 46 MB |
| x100 | 345,000 | 1.37 s | 0.19 s | 0.76 s | 1.28 s | 145 MB |

## Project layout

```
src/testdatacraft/
  schema/       schema models and YAML loader
  graph.py      table dependency order, cycle detection
  generators/   seeded column generators (registry, Indian-context generators)
  engine.py     multi-table generation, foreign keys, integrity check
  layers/       nulls, dirty values, outliers, duplicates, manifest
  quality.py    quality modes
  exporters/    csv, json, jsonl, parquet
  profiles.py   purpose profiles and row scaling
  drift.py      schema drift batches
  templates/    seven domain schemas
  infer.py      schema inference from names and sample CSVs
  llm.py        schema suggestion from a description (validated, template fallback)
  api.py        FastAPI backend          web/   React app (Vite, TypeScript)
  service.py    helpers shared by the API
  cli.py        the tdc command
tests/          pytest suite (all CLI commands, every template, determinism, invariants)
benchmarks/     speed measurement script
```

## Design decisions

- **Clean first, then break on purpose.** One engine produces valid data; quality layers
  corrupt a copy. Demo data and pipeline-test data come from the same code path.
- **Keys are sacred.** Corrupting a key makes a join fail for the wrong reason, so keys are
  protected in every mode. Orphan-row scenarios are a future, explicit option.
- **Per-column seeds.** Seeds derive from (seed, table, column), so a schema edit only changes
  the data of the columns you touched.
- **Exact cardinality.** Children are assigned by sampling without replacement, which satisfies
  min and max children exactly instead of hoping a random draw does.
- **The manifest is tested against the data.** Tests assert that its counts match what is
  really in the generated tables.
- **Parquet is typed, dirty data is not.** A mixed-type column is written as strings, with a
  warning, rather than failing.
- **Inference is rules, not AI.** Output is deterministic and reviewable, and nothing is sent
  anywhere.

## Limitations

- The REST API has no authentication; keep it on localhost.
- Everything is generated in memory: hundreds of thousands of rows are comfortable, tens of
  millions are not. The web app refuses more than 1,000,000 rows.
- Self-referencing tables (a manager column pointing at the same table) are not supported yet.
- Many-to-many relationships are modelled with a link table.
- No cross-table business rules (for example order total equals the sum of its items).
- Schema drift batches are clean data; quality modes and drift are not combined yet.
- Inference is a heuristic starting point. Columns named `col1` or `x` fall back to plain text.
- Generators are tuned for Indian-context data (names, phones, pincodes, UPI, IFSC, PAN format).
  Identifiers are format-only test values, never real people or accounts.

## Development

```bash
python -m pip install -e ".[dev,api]"
ruff check .
pytest --cov=testdatacraft --cov-report=term-missing
cd web && npm ci && npm test && npm run build
```

CI runs lint, the tests on Python 3.10, 3.12 and 3.14, a Docker build with a smoke test, and
the frontend tests and build.
