"""Built-in domain templates: ready-made multi-table schemas."""

from __future__ import annotations

from importlib import resources

import yaml

from .schema import SchemaSpec, load_schema_from_dict


def _dir():
    return resources.files("testdatacraft") / "templates"


def available() -> list[str]:
    return sorted(p.name[: -len(".yaml")] for p in _dir().iterdir() if p.name.endswith(".yaml"))


def template_text(name: str) -> str:
    if name not in available():
        raise ValueError(f"unknown template '{name}'. available: {', '.join(available())}")
    return (_dir() / f"{name}.yaml").read_text(encoding="utf-8")


def load_template(name: str) -> SchemaSpec:
    return load_schema_from_dict(yaml.safe_load(template_text(name)))
