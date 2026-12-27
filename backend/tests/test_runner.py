from datetime import timedelta

import pytest
from sqlalchemy import create_engine, select, text

from pipeline_doctor.config import parse_config
from pipeline_doctor.models import CheckRun, Incident, MetricPoint
from pipeline_doctor.runner import AVAILABILITY_CHECK, Runner
from pipeline_doctor.sources import SourceRegistry

from .conftest import NOW, make_events, minutes_ago

CONFIG = """
datasources:
  src:
    url: {url}
tables:
  - datasource: src
    table: events
    timestamp_column: updated_at
    sensitive_columns: [email]
    checks:
      - type: freshness
        max_age_minutes: 5
      - type: completeness
        columns: [customer_id]
        max_null_rate: 0.1
      - type: schema_drift
        name: schema
      - type: custom_sql
        name: broken_sql
        enabled: {broken_enabled}
        sql: SELECT * FROM table_that_does_not_exist
"""


@pytest.fixture
def setup(tmp_path, store):
    url = f"sqlite:///{tmp_path / 'src.db'}"
    engine = create_engine(url)

    def make(broken_enabled=False, clock=lambda: NOW):
        cfg = parse_config(CONFIG.format(url=url, broken_enabled=str(broken_enabled).lower()))
        sources = SourceRegistry({"src": url})
        return Runner(cfg, store, sources, clock=clock)

    yield engine, make
    engine.dispose()


def statuses(outcomes):
    return {o.check_name: o.status for o in outcomes}


def test_healthy_table_all_pass(setup, store):
    engine, make = setup
    make_events(engine, [{} for _ in range(10)])
    out = make().run_table("src.events")
    assert statuses(out) == {AVAILABILITY_CHECK: "pass", "freshness": "pass",
                             "completeness": "pass", "schema": "pass"}
    with store.session() as s:
        assert len(s.execute(select(CheckRun)).scalars().all()) == 4
        metrics = set(s.execute(select(MetricPoint.metric)).scalars())
        assert {"age_minutes", "null_rate.customer_id", "column_count"} <= metrics


def test_missing_table_opens_one_availability_incident(setup, store):
    _, make = setup
    out = make().run_table("src.events")
    assert statuses(out) == {AVAILABILITY_CHECK: "error"}
    with store.session() as s:
        inc = s.execute(select(Incident)).scalar_one()
        assert inc.check_name == AVAILABILITY_CHECK
        assert "not found" in inc.message


def test_one_broken_check_does_not_stop_the_others(setup):
    engine, make = setup
    make_events(engine, [{} for _ in range(10)])
    out = statuses(make(broken_enabled=True).run_table("src.events"))
    assert out["broken_sql"] == "error"
    assert out["freshness"] == out["completeness"] == out["schema"] == "pass"


def test_incident_lifecycle_through_runner(setup, store):
    engine, make = setup
    t = {"now": NOW}
    runner = make(clock=lambda: t["now"])
    make_events(engine, [{} for _ in range(10)])
    runner.run_table("src.events")

    make_events(engine, [{"customer_id": None, "email": "a@b.c"} for _ in range(5)] + [{}])
    for minute in (1, 2, 3):
        t["now"] = NOW + timedelta(minutes=minute)
        assert statuses(runner.run_table("src.events"))["completeness"] == "fail"
    with store.session() as s:
        inc = s.execute(select(Incident).where(Incident.check_name == "completeness")).scalar_one()
        assert inc.failure_count == 3 and inc.status == "open"
        assert inc.sample_rows and inc.sample_rows[0]["email"] == "***"

    make_events(engine, [{} for _ in range(10)])
    t["now"] = NOW + timedelta(minutes=4)
    runner.run_table("src.events")
    with store.session() as s:
        inc = s.execute(select(Incident).where(Incident.check_name == "completeness")).scalar_one()
        assert inc.status == "resolved"


def test_failed_points_are_kept_out_of_history(setup, store):
    engine, make = setup
    make_events(engine, [{"updated_at": minutes_ago(30)}])
    make().run_table("src.events")
    with store.session() as s:
        point = s.execute(select(MetricPoint).where(MetricPoint.metric == "age_minutes")).scalar_one()
        assert point.status == "fail"


def test_schema_baseline_persists_and_can_be_accepted(setup, store):
    engine, make = setup
    runner = make()
    make_events(engine, [{}])
    runner.run_table("src.events")
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE events ADD COLUMN extra VARCHAR(10)"))
    assert statuses(runner.run_table("src.events"))["schema"] == "fail"

    runner.accept_schema("src.events", "schema")
    assert statuses(runner.run_table("src.events"))["schema"] == "pass"
    with store.session() as s:
        inc = s.execute(select(Incident).where(Incident.check_name == "schema")).scalar_one()
        assert inc.status == "resolved"


def test_accept_schema_rejects_other_check_types(setup):
    _, make = setup
    with pytest.raises(ValueError):
        make().accept_schema("src.events", "freshness")
