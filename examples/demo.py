"""Quick demo: generate the ecommerce example and print a summary.

Run from the project root:  python examples/demo.py
"""

from pathlib import Path

from testdatacraft.engine import generate, validate_data
from testdatacraft.graph import generation_order
from testdatacraft.schema import load_schema

schema = load_schema(Path(__file__).parent / "ecommerce.yaml")
print("generation order:", " -> ".join(generation_order(schema)))

data = generate(schema, seed=42)
for name, table in data.items():
    print(f"\n{name}: {table.n_rows} rows")
    for row in table.head(2):
        print("  ", row)

problems = validate_data(schema, data)
print("\nintegrity check:", "OK, no problems" if not problems else problems)
