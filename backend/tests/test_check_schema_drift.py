from sqlalchemy import text

from pipeline_doctor.checks import Status
from pipeline_doctor.checks.schema_drift import diff_schemas

from .conftest import make_events, run_check

BASE = [{"name": "id", "type": "INTEGER"}, {"name": "channel", "type": "VARCHAR(20)"},
        {"name": "amount", "type": "FLOAT"}]


def test_first_run_captures_baseline(source):
    make_events(source, [{}])
    result, state = run_check(source, "schema_drift", {})
    assert result.status == Status.passed
    assert "baseline captured" in result.message
    assert [c["name"] for c in state["baseline"]][:2] == ["id", "order_id"]


def test_dropped_column_fails_then_recovers(source):
    make_events(source, [{}])
    _, state = run_check(source, "schema_drift", {})
    with source.begin() as conn:
        conn.execute(text("ALTER TABLE events DROP COLUMN email"))
    result, state = run_check(source, "schema_drift", {}, state=state)
    assert result.status == Status.failed
    assert result.details["diff"]["removed"] == ["email"]

    with source.begin() as conn:
        conn.execute(text("ALTER TABLE events ADD COLUMN email VARCHAR(50)"))
    result, _ = run_check(source, "schema_drift", {}, state=state)
    assert result.status == Status.passed


def test_rename_is_reported_as_rename(source):
    make_events(source, [{}])
    _, state = run_check(source, "schema_drift", {})
    with source.begin() as conn:
        conn.execute(text("ALTER TABLE events RENAME COLUMN category TO product_category"))
    result, _ = run_check(source, "schema_drift", {}, state=state)
    assert result.status == Status.failed
    assert result.details["diff"]["renamed"] == [{"from": "category", "to": "product_category"}]
    assert "renamed category -> product_category" in result.message


def test_ignore_columns(source):
    make_events(source, [{}])
    _, state = run_check(source, "schema_drift", {"ignore_columns": ["email"]})
    with source.begin() as conn:
        conn.execute(text("ALTER TABLE events DROP COLUMN email"))
    result, _ = run_check(source, "schema_drift", {"ignore_columns": ["email"]}, state=state)
    assert result.status == Status.passed


def test_diff_added_and_type_change():
    current = [*BASE[:2], {"name": "amount", "type": "NUMERIC(10, 2)"},
               {"name": "note", "type": "TEXT"}]
    diff = diff_schemas(BASE, current)
    assert diff["added"] == ["note"]
    assert diff["type_changed"] == [{"column": "amount", "from": "FLOAT", "to": "NUMERIC(10, 2)"}]
    assert diff["removed"] == [] and diff["renamed"] == []


def test_diff_remove_plus_add_of_other_type_is_not_a_rename():
    current = [BASE[0], BASE[2], {"name": "sales_channel", "type": "INTEGER"}]
    diff = diff_schemas(BASE, current)
    assert diff["removed"] == ["channel"] and diff["added"] == ["sales_channel"]
    assert diff["renamed"] == []
