from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

APP = Path(__file__).parent.parent / "src" / "testdatacraft" / "webapp.py"


@pytest.fixture
def app():
    at = AppTest.from_file(str(APP), default_timeout=90)
    at.run()
    return at


def test_loads_without_errors(app):
    assert not app.exception
    assert [t.value for t in app.title] == ["TestDataCraft"]
    assert [t.label for t in app.tabs] == ["Schema", "Data", "Manifest", "Schema drift", "YAML"]
    assert not app.error


def test_template_list_in_sidebar(app):
    options = app.sidebar.selectbox(key="template").options
    assert {"hospital", "banking", "ecommerce"} <= set(options)


def test_profile_sets_defaults(app):
    app.sidebar.selectbox(key="profile").set_value("pipeline_testing").run()
    assert app.sidebar.selectbox(key="mode_pipeline_testing").value == "mixed"
    assert app.sidebar.checkbox(key="manifest_pipeline_testing").value is True
    app.sidebar.selectbox(key="profile").set_value("demo").run()
    assert app.sidebar.selectbox(key="mode_demo").value == "clean"
    assert app.sidebar.checkbox(key="manifest_demo").value is False


def test_generate_shows_data_for_every_table(app):
    app.sidebar.selectbox(key="template").set_value("hospital").run()
    app.sidebar.selectbox(key="profile").set_value("pipeline_testing").run()
    app.sidebar.button(key="generate").click().run()
    assert not app.exception and not app.error
    labels = {m.label for m in app.metric}
    assert labels == {"patients", "doctors", "appointments", "billing"}
    assert len(app.dataframe) >= 4
    assert any("Injected" in c.value for c in app.caption)


def test_clean_mode_has_nothing_in_manifest(app):
    app.sidebar.selectbox(key="template").set_value("hr").run()
    app.sidebar.button(key="generate").click().run()
    assert not app.exception
    assert any("Nothing was injected" in i.value for i in app.info)


def test_changing_settings_marks_result_stale(app):
    app.sidebar.selectbox(key="template").set_value("education").run()
    app.sidebar.button(key="generate").click().run()
    assert app.metric
    app.sidebar.number_input(key="seed").set_value(7).run()
    assert not app.metric
    assert any("changed since the last run" in i.value for i in app.info)


def test_big_scale_warns(app):
    app.sidebar.selectbox(key="template").set_value("logistics").run()
    app.sidebar.selectbox(key="profile").set_value("load_testing").run()
    assert any("will take a while" in w.value for w in app.sidebar.warning)


def test_schema_edit_error_disables_generation(app):
    app.sidebar.selectbox(key="template").set_value("hospital").run()
    # make the first table's row count impossible for its relationships
    app.number_input(key="rows_template:hospital_appointments").set_value(1).run()
    assert not app.exception
    assert app.sidebar.button(key="generate").disabled


def test_table_heading_follows_the_row_count(app):
    app.sidebar.selectbox(key="template").set_value("hospital").run()
    assert "(300 rows, 7 columns)" in app.expander[0].label
    app.number_input(key="rows_template:hospital_patients").set_value(450).run()
    assert not app.exception
    assert "(450 rows, 7 columns)" in app.expander[0].label
