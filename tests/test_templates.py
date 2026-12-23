import pytest

from testdatacraft import templates
from testdatacraft.drift import run_drift
from testdatacraft.engine import check_feasibility, generate, validate_data
from testdatacraft.infer import schema_to_yaml
from testdatacraft.profiles import scale_schema
from testdatacraft.quality import apply_quality

NAMES = templates.available()


def test_expected_templates_exist():
    assert {"ecommerce", "food_delivery", "hospital", "banking", "hr", "education",
            "logistics"} <= set(NAMES)


def test_unknown_template():
    with pytest.raises(ValueError, match="available"):
        templates.load_template("nope")


@pytest.mark.parametrize("name", NAMES)
def test_template_is_valid_and_documented(name):
    schema = templates.load_template(name)
    assert schema.name == name and schema.description
    assert len(schema.tables) >= 3 and schema.relationships
    assert check_feasibility(schema) == []


@pytest.mark.parametrize("name", NAMES)
def test_template_generates_valid_clean_data(name):
    schema = templates.load_template(name)
    data = generate(schema, seed=1)
    assert validate_data(schema, data) == []


@pytest.mark.parametrize("name", NAMES)
def test_template_works_in_mixed_mode_without_orphans(name):
    schema = templates.load_template(name)
    data, manifest = apply_quality(schema, generate(schema, seed=2), "mixed", seed=2)
    assert manifest.events
    assert not any("orphan" in p for p in validate_data(schema, data))


@pytest.mark.parametrize("name", NAMES)
def test_template_scales_and_drifts(name):
    schema = templates.load_template(name)
    assert check_feasibility(scale_schema(schema, 0.5)) == []
    batches = run_drift(schema, batches=3, seed=1)
    assert len(batches) == 3


@pytest.mark.parametrize("name", NAMES)
def test_template_text_matches_loaded_schema(name):
    text = templates.template_text(name)
    assert text.startswith("name:") and name in text
    assert schema_to_yaml(templates.load_template(name))  # dumps without error
