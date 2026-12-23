"""Measure generation speed on your machine.

Run from the project root:  python benchmarks/run_benchmarks.py
"""

import tempfile
import time

from testdatacraft import apply_quality, generate, templates
from testdatacraft.exporters import export_dataset
from testdatacraft.profiles import scale_schema

try:
    import resource  # not available on Windows
except ImportError:  # pragma: no cover
    resource = None


def peak_mb() -> str:
    if resource is None:
        return "n/a"
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return f"{peak / 1024:.0f}"  # kilobytes on Linux


def timed(fn):
    start = time.perf_counter()
    result = fn()
    return result, time.perf_counter() - start


def measure(base, factor: int) -> str:
    schema = scale_schema(base, factor)
    rows = sum(t.rows for t in schema.tables)
    clean, t_gen = timed(lambda: generate(schema, seed=42))
    (mixed, manifest), t_mix = timed(lambda: apply_quality(schema, clean, "mixed", seed=42))
    with tempfile.TemporaryDirectory() as tmp:
        _, t_csv = timed(lambda: export_dataset(mixed, tmp, "csv", manifest=manifest))
    with tempfile.TemporaryDirectory() as tmp:
        _, t_jsonl = timed(lambda: export_dataset(mixed, tmp, "jsonl"))
    return (
        f"{'x' + str(factor):>6} {rows:>9,} {t_gen:>8.2f}s {t_mix:>6.2f}s "
        f"{t_csv:>6.2f}s {t_jsonl:>6.2f}s  {peak_mb():>6}"
    )


def main() -> None:
    base = templates.load_template("ecommerce")
    print("ecommerce template: customers, products, orders, order_items, seed 42")
    print(f"{'scale':>6} {'rows':>9} {'generate':>9} {'mixed':>7} {'csv':>7} {'jsonl':>7}  peak MB")
    for factor in (1, 10, 100):
        print(measure(base, factor))


if __name__ == "__main__":
    main()
