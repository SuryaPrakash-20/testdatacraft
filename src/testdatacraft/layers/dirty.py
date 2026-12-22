"""Dirty-data layer: valid values are replaced by realistic *bad* ones
(wrong formats, wrong types, placeholder text) that pipelines must handle."""

from __future__ import annotations

import calendar
import random
from datetime import date, datetime
from typing import Any

from ..generators import GenContext
from ..schema import ColumnSpec, ColumnType
from .common import LayerContext, pct_to_count, pick_rows


def _options(value: Any, col: ColumnSpec) -> list[tuple[str, Any]]:
    t = col.type
    if t == ColumnType.STRING:
        s = str(value)
        opts = [
            ("padded", f"  {s} "),
            ("upper", s.upper()),
            ("lower", s.lower()),
            ("empty", ""),
            ("na_text", "N/A"),
        ]
        if col.generator == "phone_in" and s.startswith("+91") and len(s) == 13:
            opts += [
                ("no_country_code", s[3:]),
                ("spaced", f"{s[:3]} {s[3:8]} {s[8:]}"),
                ("short", s[:-3]),
            ]
        if col.generator == "email":
            opts += [("missing_at", s.replace("@", "")), ("spaces", s.replace("@", " @ "))]
        return opts
    if t == ColumnType.INT:
        return [
            ("number_as_text", str(value)),
            ("float_text", f"{value}.0"),
            ("na_text", "N/A"),
            ("empty", ""),
            ("garbage", "abc"),
        ]
    if t == ColumnType.DECIMAL:
        return [
            ("comma_decimal", str(value).replace(".", ",")),
            ("currency_prefix", f"Rs.{value}"),
            ("na_text", "N/A"),
            ("garbage", "abc"),
        ]
    if t == ColumnType.DATETIME and isinstance(value, datetime):
        return [
            ("date_only", value.date().isoformat()),
            ("dmy_slash", value.strftime("%d/%m/%Y %H:%M")),
            ("epoch_text", str(calendar.timegm(value.timetuple()))),
            ("na_text", "N/A"),
        ]
    if t == ColumnType.DATE and isinstance(value, date):
        return [
            ("dmy_slash", value.strftime("%d/%m/%Y")),
            ("mdy_dash", value.strftime("%m-%d-%y")),
            ("epoch_text", str(calendar.timegm(value.timetuple()))),
            ("invalid_date", "31-02-2026"),
            ("na_text", "N/A"),
        ]
    if t == ColumnType.BOOL:
        yes = bool(value)
        return [
            ("yes_no", "yes" if yes else "no"),
            ("y_n", "Y" if yes else "N"),
            ("one_zero", "1" if yes else "0"),
            ("upper_text", "TRUE" if yes else "FALSE"),
        ]
    if t == ColumnType.UUID:
        s = str(value)
        return [("upper", s.upper()), ("no_hyphens", s.replace("-", "")), ("truncated", s[:-4])]
    if t == ColumnType.ENUM:
        s = str(value)
        opts = [("upper", s.upper()), ("padded", f"{s} "), ("unknown_value", "UNKNOWN")]
        if len(s) > 1:
            opts.append(("typo", s[:-1]))
        return opts
    return [("garbage", "???")]


def dirty_value(value: Any, col: ColumnSpec, rng: random.Random) -> tuple[str, Any]:
    """Return (kind, dirty_value), guaranteed different from the original."""
    opts = [(k, v) for k, v in _options(value, col) if v != value or type(v) is not type(value)]
    if not opts:
        opts = [("garbage", "???")]
    return rng.choice(opts)


def apply_dirty(lc: LayerContext) -> None:
    if not lc.config.dirty:
        return
    for table in lc.schema.tables:
        cols = lc.tables[table.name]
        n = len(next(iter(cols.values())))
        for col in table.columns:
            if (table.name, col.name) in lc.protected:
                continue
            k = pct_to_count(n, col.dirty_pct or lc.config.default_dirty_pct)
            if not k:
                continue
            rng = GenContext.create(lc.seed, "quality", table.name, col.name, "dirty").rng
            for row in pick_rows(rng, n, k, lc.touched[(table.name, col.name)]):
                original = cols[col.name][row]
                if original is None:
                    continue
                kind, value = dirty_value(original, col, rng)
                cols[col.name][row] = value
                lc.record(table.name, row, col.name, "dirty", kind, original, value)

