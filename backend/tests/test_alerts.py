import json
from datetime import timedelta

import httpx
from sqlalchemy import select

from pipeline_doctor.alerts import AlertSender, discord_payload, slack_payload
from pipeline_doctor.incidents import AlertRequest
from pipeline_doctor.models import AlertLog, Incident, IncidentEvent

from .conftest import NOW

REQ = AlertRequest(
    incident_id=12, event="opened", table_key="shop.orders", check_name="freshness",
    check_type="freshness", severity="critical", title="freshness failed",
    message="data is stale", observed="12 min old", expected="within 2 min",
)


class Recorder:
    def __init__(self, status: int = 204):
        self.calls: list[tuple[str, dict]] = []
        self.status = status

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append((str(request.url), json.loads(request.content)))
        return httpx.Response(self.status)


def sender(store, recorder, clock=lambda: NOW, **kw) -> AlertSender:
    with store.session() as s:  # the incident the alerts belong to
        s.add(Incident(id=REQ.incident_id, table_key=REQ.table_key, check_name=REQ.check_name,
                       check_type=REQ.check_type, title=REQ.title))
    return AlertSender(store, dashboard_url="http://dash", discord_url="https://discord.test/hook",
                       slack_url="https://slack.test/hook", transport=httpx.MockTransport(recorder),
                       clock=clock, **kw)


def test_payloads_link_to_incident():
    d = discord_payload(REQ, "http://dash/incidents/12")
    assert d["embeds"][0]["url"] == "http://dash/incidents/12"
    assert "Incident opened" in d["embeds"][0]["title"]
    s = slack_payload(REQ, "http://dash/incidents/12")
    assert "<http://dash/incidents/12|#12>" in s["blocks"][0]["text"]["text"]


def test_resolved_payload_is_green():
    resolved = AlertRequest(**{**REQ.__dict__, "event": "resolved"})
    assert discord_payload(resolved, "x")["embeds"][0]["color"] == 0x30A46C
    assert slack_payload(resolved, "x")["text"].startswith("Resolved")


def test_sends_to_both_channels_and_logs(store):
    rec = Recorder()
    out = sender(store, rec).send(REQ)
    assert out == {"discord": "sent", "slack": "sent"}
    assert [url for url, _ in rec.calls] == ["https://discord.test/hook", "https://slack.test/hook"]
    with store.session() as s:
        assert s.execute(select(AlertLog.status)).scalars().all() == ["sent", "sent"]
        kinds = s.execute(select(IncidentEvent.kind)).scalars().all()
        assert kinds == ["alert_sent", "alert_sent"]


def test_rate_limit_stops_a_flapping_check(store):
    rec = Recorder()
    t = {"now": NOW}
    s = sender(store, rec, clock=lambda: t["now"], rate_limit_max=2,
               rate_limit_window_seconds=600)
    results = []
    for i in range(4):
        t["now"] = NOW + timedelta(minutes=i)
        results.append(s.send(REQ)["discord"])
    assert results == ["sent", "sent", "rate_limited", "rate_limited"]
    assert len(rec.calls) == 4  # 2 per channel

    t["now"] = NOW + timedelta(minutes=15)  # the window has passed
    assert s.send(REQ)["discord"] == "sent"


def test_failed_webhook_is_recorded_not_raised(store):
    out = sender(store, Recorder(status=500)).send(REQ)
    assert out == {"discord": "failed", "slack": "failed"}
    with store.session() as s:
        errors = s.execute(select(AlertLog.error)).scalars().all()
        assert all("500" in e for e in errors)


def test_no_channels_configured_is_a_noop(store):
    s = AlertSender(store, dashboard_url="http://dash")
    assert s.send(REQ) == {}
