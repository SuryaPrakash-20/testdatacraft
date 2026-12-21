from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from .models import SchemaSpec


def load_schema_from_dict(data: dict[str, Any]) -> SchemaSpec:
    return SchemaSpec.model_validate(data)


def load_schema(path: str | Path) -> SchemaSpec:
    with open(path, encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"{path}: schema file must contain a mapping at the top level")
    return load_schema_from_dict(data)
