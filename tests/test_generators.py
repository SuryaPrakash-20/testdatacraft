import re
from datetime import date
from decimal import Decimal

import pytest

from testdatacraft.generators import (
    UnknownGeneratorError,
    generate_column,
    resolve_generator_name,
)
from testdatacraft.schema import ColumnSpec


def col(**kw) -> ColumnSpec:
    return ColumnSpec(name=kw.pop("name", "c"), **kw)


def test_row_count():
    assert len(generate_column(col(type="int"), 250, seed=1)) == 250


def test_same_seed_same_data():
    c = col(type="string", generator="person_name")
    assert generate_column(c, 50, seed=7) == generate_column(c, 50, seed=7)


def test_different_seed_different_data():
    c = col(type="int", params={"min": 0, "max": 10**9})
    assert generate_column(c, 50, seed=1) != generate_column(c, 50, seed=2)


def test_scope_changes_data():
    c = col(type="int", params={"min": 0, "max": 10**9})
    a = generate_column(c, 50, seed=1, scope="orders")
    b = generate_column(c, 50, seed=1, scope="customers")
    assert a != b


def test_columns_are_independent():
    a = col(name="a", type="int", params={"min": 0, "max": 10**9})
    b = col(name="b", type="int", params={"min": 0, "max": 10**9})
    assert generate_column(a, 20, seed=3) != generate_column(b, 20, seed=3)


def test_uuid_valid_and_unique():
    vals = generate_column(col(type="uuid"), 2000, seed=1)
    assert len(set(vals)) == 2000
    assert all(re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", v) for v in vals)


def test_int_range():
    vals = generate_column(col(type="int", params={"min": 5, "max": 9}), 500, seed=1)
    assert min(vals) >= 5 and max(vals) <= 9


def test_int_primary_key_is_sequence():
    c = col(type="int", primary_key=True)
    assert resolve_generator_name(c) == "sequence"
    assert generate_column(c, 5, seed=1) == [1, 2, 3, 4, 5]


def test_decimal_bounds_and_places():
    vals = generate_column(col(type="decimal", params={"min": 80, "max": 2500}), 500, seed=1)
    assert all(isinstance(v, Decimal) for v in vals)
    assert all(Decimal("80") <= v <= Decimal("2500") for v in vals)
    assert all(v == v.quantize(Decimal("0.01")) for v in vals)


def test_enum_values_and_weights():
    c = col(type="enum", params={"values": ["a", "b"], "weights": [1, 0]})
    assert set(generate_column(c, 100, seed=1)) == {"a"}


def test_enum_requires_values():
    with pytest.raises(ValueError):
        generate_column(col(type="enum"), 5, seed=1)


def test_enum_weights_length_mismatch():
    with pytest.raises(ValueError):
        generate_column(col(type="enum", params={"values": ["a", "b"], "weights": [1]}), 5, seed=1)


def test_date_bounds():
    c = col(type="date", params={"start": "2025-01-01", "end": "2025-01-31"})
    vals = generate_column(c, 300, seed=1)
    assert all(date(2025, 1, 1) <= v <= date(2025, 1, 31) for v in vals)


def test_bool_probability():
    all_true = generate_column(col(type="bool", params={"p_true": 1.0}), 50, seed=1)
    assert all(all_true)


def test_phone_in_format():
    vals = generate_column(col(type="string", generator="phone_in"), 500, seed=1)
    assert all(re.fullmatch(r"\+91[6-9]\d{9}", v) for v in vals)


def test_person_name_and_city_nonempty():
    names = generate_column(col(type="string", generator="person_name"), 50, seed=1)
    cities = generate_column(col(type="string", generator="city"), 50, seed=1)
    assert all(isinstance(v, str) and v for v in names + cities)


def test_email_shape():
    vals = generate_column(col(type="string", generator="email"), 50, seed=1)
    assert all("@" in v for v in vals)


def test_unknown_generator():
    with pytest.raises(UnknownGeneratorError):
        generate_column(col(type="string", generator="nope"), 5, seed=1)


def test_defaults_per_type():
    for t in ["uuid", "int", "decimal", "string", "bool", "date", "datetime"]:
        assert len(generate_column(col(type=t), 3, seed=1)) == 3
