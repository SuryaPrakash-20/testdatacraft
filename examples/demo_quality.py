"""Compare quality modes on the ecommerce example and write a manifest.

Run from the project root:  python examples/demo_quality.py
"""

import json
from pathlib import Path

from testdatacraft.engine import generate
from testdatacraft.quality import apply_quality, profile_data
from testdatacraft.schema import load_schema

schema = load_schema(Path(__file__).parent / "ecommerce.yaml")
clean = generate(schema, seed=42)

for mode in ("clean", "realistic", "mixed"):
    out, manifest = apply_quality(schema, clean, mode, seed=42)
    rows = sum(t.n_rows for t in out.values())
    print(
        f"{mode:10} events={len(manifest.events):4}  "
        f"duplicate_rows={len(manifest.duplicates):3}  total_rows={rows}"
    )

out, manifest = apply_quality(schema, clean, "mixed", seed=42)

print("\nmanifest summary for customers (what was injected, per column):")
print(json.dumps(manifest.summary()["customers"], indent=2))

print("\ntype mix in order_items.quantity after mixed mode:")
print(profile_data(out)["order_items"]["quantity"])

print("\nsample events:")
for e in manifest.events[:8]:
    print(f"  {e.table}[{e.row}].{e.column}  {e.layer}/{e.kind}:  {e.original!r} -> {e.value!r}")

Path("output").mkdir(exist_ok=True)
manifest.to_json("output/manifest_mixed.json")
print("\nfull manifest written to output/manifest_mixed.json")
