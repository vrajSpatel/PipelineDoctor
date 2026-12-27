from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from pipeline_doctor.api.app import build_context, create_app
from pipeline_doctor.config import parse_config
from pipeline_doctor.settings import get_settings

from .conftest import make_events

CONFIG = """
datasources:
  src:
    url: {url}
tables:
  - datasource: src
    table: events
    timestamp_column: updated_at
    checks:
      - type: completeness
        columns: [customer_id]
        max_null_rate: 0.1
      - type: schema_drift
        name: schema
      - type: custom_sql
        name: rule
        severity: warning
        sql: SELECT * FROM events WHERE amount > 1000
"""


@pytest.fixture
def api(tmp_path, store):
    url = f"sqlite:///{tmp_path / 'src.db'}"
    engine = create_engine(url)
    make_events(engine, [{} for _ in range(10)])
    settings = replace(get_settings(), discord_webhook_url="", slack_webhook_url="",
                       dashboard_url="http://dash")
    ctx = build_context(settings=settings, config=parse_config(CONFIG.format(url=url)),
                        store=store)
    with TestClient(create_app(ctx, start_scheduler=False)) as client:
        yield client, engine
    engine.dispose()


def test_health(api):
    client, _ = api
    assert client.get("/api/health").json() == {"status": "ok"}


def test_tables_unknown_before_first_run(api):
    client, _ = api
    tables = client.get("/api/tables").json()
    assert tables[0]["key"] == "src.events"
    assert tables[0]["health"] == "unknown"
    assert [c["name"] for c in tables[0]["checks"]] == ["table_available", "completeness",
                                                       "schema", "rule"]


def test_run_now_then_green(api):
    client, _ = api
    out = client.post("/api/tables/src.events/run").json()
    assert {o["status"] for o in out} == {"pass"}
    table = client.get("/api/tables/src.events").json()
    assert table["health"] == "green"
    assert {"check_name": "completeness", "metric": "null_rate.customer_id"} in table["metrics"]
    assert "completeness" in table["raw_yaml"]


def test_warning_check_turns_table_yellow(api):
    client, engine = api
    make_events(engine, [{"amount": 5000.0}, {}])
    client.post("/api/tables/src.events/run")
    assert client.get("/api/tables/src.events").json()["health"] == "yellow"


def test_incident_flow_ack_and_resolve(api):
    client, engine = api
    make_events(engine, [{"customer_id": None} for _ in range(5)])
    client.post("/api/tables/src.events/run")

    assert client.get("/api/tables/src.events").json()["health"] == "red"
    incidents = client.get("/api/incidents", params={"status": "active"}).json()
    assert len(incidents) == 1 and incidents[0]["check_name"] == "completeness"
    inc_id = incidents[0]["id"]

    detail = client.get(f"/api/incidents/{inc_id}").json()
    assert detail["dashboard_link"] == f"http://dash/incidents/{inc_id}"
    assert len(detail["sample_rows"]) == 5
    assert detail["events"][0]["kind"] == "opened"

    acked = client.post(f"/api/incidents/{inc_id}/acknowledge", json={"by": "vraj"}).json()
    assert acked["status"] == "acknowledged" and acked["acknowledged_by"] == "vraj"
    assert client.post(f"/api/incidents/{inc_id}/acknowledge").status_code == 409

    resolved = client.post(f"/api/incidents/{inc_id}/resolve").json()
    assert resolved["status"] == "resolved" and resolved["resolved_by"] == "dashboard"
    assert client.post(f"/api/incidents/{inc_id}/resolve").status_code == 409

    summary = client.get("/api/summary").json()
    assert summary["red"] == 1 and summary["open_incidents"] == 0


def test_metrics_endpoint(api):
    client, _ = api
    client.post("/api/tables/src.events/run")
    client.post("/api/tables/src.events/run")
    series = client.get("/api/tables/src.events/metrics",
                        params={"metric": "null_rate.customer_id"}).json()
    assert len(series) == 1
    assert len(series[0]["points"]) == 2
    assert series[0]["points"][0]["upper"] == 0.1


def test_accept_schema_endpoint(api):
    client, engine = api
    client.post("/api/tables/src.events/run")
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE events ADD COLUMN note VARCHAR(10)"))
    client.post("/api/tables/src.events/run")
    assert client.get("/api/incidents", params={"check": "schema"}).json()[0]["status"] == "open"

    r = client.post("/api/tables/src.events/checks/schema/accept-schema")
    assert r.status_code == 200
    client.post("/api/tables/src.events/run")
    assert client.get("/api/incidents", params={"check": "schema"}).json()[0]["status"] == \
        "resolved"
    assert client.post("/api/tables/src.events/checks/rule/accept-schema").status_code == 400


def test_config_endpoint(api):
    client, _ = api
    cfg = client.get("/api/config").json()
    assert cfg["tables"][0]["key"] == "src.events"
    assert "volume" in cfg["check_types"]


def test_404s(api):
    client, _ = api
    assert client.get("/api/tables/nope").status_code == 404
    assert client.get("/api/incidents/999").status_code == 404
