from datetime import timedelta

import pytest
from sqlalchemy import func, select

from pipeline_doctor.checks import CheckResult
from pipeline_doctor.incidents import (
    IncidentStateError,
    acknowledge,
    mask_rows,
    process_result,
    resolve,
)
from pipeline_doctor.models import Incident, IncidentEvent

from .conftest import NOW


def process(s, result, now=NOW, check="freshness", **kw):
    args = dict(table_key="shop.orders", check_name=check, check_type="freshness",
                severity="critical", result=result, now=now,
                sensitive_columns=["email"], mask_sensitive=True, sample_limit=3)
    args.update(kw)
    return process_result(s, **args)


def test_failure_opens_incident_and_alert(store):
    with store.session() as s:
        alert = process(s, CheckResult.fail("stale", observed="12 min", expected="5 min"))
    assert alert is not None and alert.event == "opened"
    with store.session() as s:
        inc = s.execute(select(Incident)).scalar_one()
        assert inc.status == "open" and inc.failure_count == 1
        assert inc.observed == "12 min" and inc.expected == "5 min"
        assert [e.kind for e in inc.events] == ["opened"]


def test_repeat_failures_attach_to_open_incident(store):
    with store.session() as s:
        process(s, CheckResult.fail("stale 1"))
    for i in range(3):
        with store.session() as s:
            alert = process(s, CheckResult.fail(f"stale {i + 2}"),
                            now=NOW + timedelta(minutes=i + 1))
            assert alert is None  # no new alert for a repeat
    with store.session() as s:
        incidents = s.execute(select(Incident)).scalars().all()
        assert len(incidents) == 1
        assert incidents[0].failure_count == 4
        assert incidents[0].message == "stale 4"


def test_passing_run_resolves_and_alerts(store):
    with store.session() as s:
        process(s, CheckResult.fail("stale"))
    with store.session() as s:
        alert = process(s, CheckResult.ok("fresh"), now=NOW + timedelta(minutes=2))
    assert alert.event == "resolved"
    with store.session() as s:
        inc = s.execute(select(Incident)).scalar_one()
        assert inc.status == "resolved" and inc.resolved_by == "auto"
        assert inc.resolved_at == NOW + timedelta(minutes=2)


def test_pass_without_incident_does_nothing(store):
    with store.session() as s:
        assert process(s, CheckResult.ok("fine")) is None
        assert s.execute(select(func.count()).select_from(Incident)).scalar_one() == 0


def test_acknowledged_incident_still_collects_failures(store):
    with store.session() as s:
        process(s, CheckResult.fail("bad"))
    with store.session() as s:
        inc = s.execute(select(Incident)).scalar_one()
        acknowledge(s, inc, "vraj", NOW)
    with store.session() as s:
        assert process(s, CheckResult.fail("still bad")) is None
        inc = s.execute(select(Incident)).scalar_one()
        assert inc.status == "acknowledged" and inc.failure_count == 2
        assert inc.acknowledged_by == "vraj"


def test_manual_resolve_then_new_failure_opens_new_incident(store):
    with store.session() as s:
        process(s, CheckResult.fail("bad"))
    with store.session() as s:
        alert = resolve(s, s.execute(select(Incident)).scalar_one(), "vraj", NOW)
        assert alert.event == "resolved"
    with store.session() as s:
        assert process(s, CheckResult.fail("bad again")).event == "opened"
        assert s.execute(select(func.count()).select_from(Incident)).scalar_one() == 2


def test_invalid_transitions(store):
    with store.session() as s:
        process(s, CheckResult.fail("bad"))
    with store.session() as s:
        inc = s.execute(select(Incident)).scalar_one()
        resolve(s, inc, "a", NOW)
        with pytest.raises(IncidentStateError):
            resolve(s, inc, "a", NOW)
        with pytest.raises(IncidentStateError):
            acknowledge(s, inc, "a", NOW)


def test_error_opens_critical_incident(store):
    with store.session() as s:
        process(s, CheckResult.error("column 'x' not found"), severity="warning")
    with store.session() as s:
        inc = s.execute(select(Incident)).scalar_one()
        assert inc.severity == "critical"
        assert inc.title.startswith("Check error")


def test_sample_rows_are_capped_and_masked(store):
    rows = [{"id": i, "email": f"u{i}@x.com", "EMAIL_2": "keep"} for i in range(10)]
    with store.session() as s:
        process(s, CheckResult.fail("nulls", sample_rows=rows))
    with store.session() as s:
        inc = s.execute(select(Incident)).scalar_one()
        assert len(inc.sample_rows) == 3
        assert all(r["email"] == "***" for r in inc.sample_rows)
        assert inc.sample_rows[0]["EMAIL_2"] == "keep"


def test_mask_rows_case_insensitive_and_keeps_nulls():
    out = mask_rows([{"Email": "a@b.c", "email2": None}, {"Email": None}], ["email"])
    assert out == [{"Email": "***", "email2": None}, {"Email": None}]


def test_events_timeline(store):
    with store.session() as s:
        process(s, CheckResult.fail("bad"))
    with store.session() as s:
        process(s, CheckResult.ok("good"), now=NOW + timedelta(minutes=1))
    with store.session() as s:
        kinds = s.execute(select(IncidentEvent.kind).order_by(IncidentEvent.id)).scalars().all()
        assert kinds == ["opened", "resolved"]
