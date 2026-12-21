"""Built-in column generators. Each returns a list of n *clean, valid* values.
Nulls and dirty data are applied later by the quality layers, never here."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from ..schema import ColumnSpec
from .context import GenContext
from .registry import register


def _p(col: ColumnSpec, key: str, default: Any) -> Any:
    return col.params.get(key, default)


@register("uuid")
def gen_uuid(ctx: GenContext, col: ColumnSpec, n: int) -> list[str]:
    return [str(uuid.UUID(int=ctx.rng.getrandbits(128), version=4)) for _ in range(n)]


@register("sequence")
def gen_sequence(ctx: GenContext, col: ColumnSpec, n: int) -> list[int]:
    start = int(_p(col, "start", 1))
    return list(range(start, start + n))


@register("int")
def gen_int(ctx: GenContext, col: ColumnSpec, n: int) -> list[int]:
    lo, hi = int(_p(col, "min", 0)), int(_p(col, "max", 1000))
    if hi < lo:
        raise ValueError(f"column '{col.name}': max < min")
    return [ctx.rng.randint(lo, hi) for _ in range(n)]


@register("decimal")
def gen_decimal(ctx: GenContext, col: ColumnSpec, n: int) -> list[Decimal]:
    lo, hi = float(_p(col, "min", 0)), float(_p(col, "max", 1000))
    places = int(_p(col, "places", 2))
    if hi < lo:
        raise ValueError(f"column '{col.name}': max < min")
    quant = Decimal(1).scaleb(-places)
    return [
        Decimal(str(ctx.rng.uniform(lo, hi))).quantize(quant, rounding=ROUND_HALF_UP)
        for _ in range(n)
    ]


@register("bool")
def gen_bool(ctx: GenContext, col: ColumnSpec, n: int) -> list[bool]:
    p_true = float(_p(col, "p_true", 0.5))
    return [ctx.rng.random() < p_true for _ in range(n)]


@register("enum")
def gen_enum(ctx: GenContext, col: ColumnSpec, n: int) -> list[Any]:
    values = _p(col, "values", None)
    if not values:
        raise ValueError(f"column '{col.name}': enum needs params.values")
    weights = _p(col, "weights", None)
    if weights is not None and len(weights) != len(values):
        raise ValueError(f"column '{col.name}': weights length must match values")
    return ctx.rng.choices(values, weights=weights, k=n)


@register("date")
def gen_date(ctx: GenContext, col: ColumnSpec, n: int) -> list[date]:
    start = date.fromisoformat(str(_p(col, "start", "2024-01-01")))
    end = date.fromisoformat(str(_p(col, "end", "2026-12-31")))
    if end < start:
        raise ValueError(f"column '{col.name}': end < start")
    span = (end - start).days
    return [start + timedelta(days=ctx.rng.randint(0, span)) for _ in range(n)]


@register("datetime")
def gen_datetime(ctx: GenContext, col: ColumnSpec, n: int) -> list[datetime]:
    start = datetime.fromisoformat(str(_p(col, "start", "2024-01-01T00:00:00")))
    end = datetime.fromisoformat(str(_p(col, "end", "2026-12-31T23:59:59")))
    if end < start:
        raise ValueError(f"column '{col.name}': end < start")
    span = int((end - start).total_seconds())
    return [start + timedelta(seconds=ctx.rng.randint(0, span)) for _ in range(n)]


@register("person_name")
def gen_person_name(ctx: GenContext, col: ColumnSpec, n: int) -> list[str]:
    return [ctx.faker.name() for _ in range(n)]


@register("email")
def gen_email(ctx: GenContext, col: ColumnSpec, n: int) -> list[str]:
    return [ctx.faker.email() for _ in range(n)]


@register("city")
def gen_city(ctx: GenContext, col: ColumnSpec, n: int) -> list[str]:
    return [ctx.faker.city() for _ in range(n)]


@register("word")
def gen_word(ctx: GenContext, col: ColumnSpec, n: int) -> list[str]:
    return [ctx.faker.word() for _ in range(n)]


@register("phone_in")
def gen_phone_in(ctx: GenContext, col: ColumnSpec, n: int) -> list[str]:
    out = []
    for _ in range(n):
        first = ctx.rng.choice("6789")
        rest = "".join(ctx.rng.choice("0123456789") for _ in range(9))
        out.append(f"+91{first}{rest}")
    return out
