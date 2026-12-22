"""Show how the schema drifts across batches.

Run from the project root:  python examples/demo_drift.py
"""

from pathlib import Path

from testdatacraft.drift import run_drift
from testdatacraft.schema import load_schema

schema = load_schema(Path(__file__).parent / "ecommerce.yaml")
for batch in run_drift(schema, batches=4, seed=42, ops_per_batch=2):
    print(f"{batch.name}: {len(batch.changes)} changes")
    for change in batch.changes:
        print("   ", change)
    print("    customers columns:", list(batch.data["customers"].columns))
