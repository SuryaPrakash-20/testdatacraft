"""TestDataCraft: purpose-driven test data for ETL / data pipeline testing."""

__version__ = "0.1.0"

from . import templates  # noqa: E402
from .drift import run_drift  # noqa: E402
from .engine import generate, validate_data  # noqa: E402
from .quality import apply_quality  # noqa: E402
from .schema import load_schema  # noqa: E402

__all__ = [
    "__version__",
    "apply_quality",
    "generate",
    "load_schema",
    "run_drift",
    "templates",
    "validate_data",
]
