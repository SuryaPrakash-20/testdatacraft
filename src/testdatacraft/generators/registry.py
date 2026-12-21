from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..schema import ColumnSpec

GeneratorFn = Callable[["GenContext", ColumnSpec, int], list[Any]]

GENERATORS: dict[str, GeneratorFn] = {}


def register(name: str) -> Callable[[GeneratorFn], GeneratorFn]:
    def deco(fn: GeneratorFn) -> GeneratorFn:
        if name in GENERATORS:
            raise ValueError(f"generator '{name}' already registered")
        GENERATORS[name] = fn
        return fn

    return deco


class UnknownGeneratorError(KeyError):
    pass


def get_generator(name: str) -> GeneratorFn:
    try:
        return GENERATORS[name]
    except KeyError:
        raise UnknownGeneratorError(
            f"unknown generator '{name}'. available: {sorted(GENERATORS)}"
        ) from None


from .context import GenContext  # noqa: E402  (avoid circular import at type level)
