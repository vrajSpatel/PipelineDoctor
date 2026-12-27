"""Discord and Slack alerts through incoming webhooks, with a per-check rate limit.

The rate limit protects the channel from a flapping check (one that fails and
passes every few minutes): each check can send at most ``max`` alerts per
channel in a rolling window. Suppressed alerts are still written to the
incident timeline, so nothing is lost; it just is not posted.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timedelta

import httpx
from sqlalchemy import func, select

from pipeline_doctor.db import MetadataStore
from pipeline_doctor.incidents import AlertRequest
from pipeline_doctor.models import AlertLog, IncidentEvent, utcnow

log = logging.getLogger(__name__)

RED, GREEN = 0xE5484D, 0x30A46C


def _clip(text: str | None, limit: int) -> str:
    text = text or "-"
    return text if len(text) <= limit else text[: limit - 3] + "..."


def discord_payload(req: AlertRequest, link: str) -> dict:
    opened = req.event == "opened"
    return {
        "username": "Pipeline Doctor",
        "embeds": [{
            "title": _clip(f"{'Incident opened' if opened else 'Resolved'}: #{req.incident_id} "
                           f"{req.table_key} / {req.check_name}", 256),
            "url": link,
            "description": _clip(req.message, 2000),
            "color": RED if opened else GREEN,
            "fields": [
                {"name": "Table", "value": _clip(req.table_key, 1024), "inline": True},
                {"name": "Check", "value": _clip(f"{req.check_name} ({req.check_type})", 1024),
                 "inline": True},
                {"name": "Severity", "value": req.severity, "inline": True},
                {"name": "Observed", "value": _clip(req.observed, 1024), "inline": False},
                {"name": "Expected", "value": _clip(req.expected, 1024), "inline": False},
            ],
        }],
    }


def slack_payload(req: AlertRequest, link: str) -> dict:
    opened = req.event == "opened"
    icon = ":red_circle:" if opened else ":large_green_circle:"
    head = f"{icon} *{'Incident opened' if opened else 'Resolved'}* <{link}|#{req.incident_id}>"
    return {
        "text": f"{'Incident opened' if opened else 'Resolved'}: {req.table_key} / "
                f"{req.check_name}",
        "blocks": [
            {"type": "section", "text": {"type": "mrkdwn",
             "text": _clip(f"{head} `{req.table_key}` / `{req.check_name}`\n{req.message}",
                           2900)}},
            {"type": "section", "fields": [
                {"type": "mrkdwn", "text": _clip(f"*Observed*\n{req.observed}", 1900)},
                {"type": "mrkdwn", "text": _clip(f"*Expected*\n{req.expected}", 1900)},
                {"type": "mrkdwn", "text": f"*Severity*\n{req.severity}"},
                {"type": "mrkdwn", "text": f"*Check type*\n{req.check_type}"},
            ]},
        ],
    }


PAYLOADS: dict[str, Callable[[AlertRequest, str], dict]] = {
    "discord": discord_payload,
    "slack": slack_payload,
}


class AlertSender:
    def __init__(
        self,
        store: MetadataStore,
        *,
        dashboard_url: str,
        discord_url: str = "",
        slack_url: str = "",
        rate_limit_max: int = 4,
        rate_limit_window_seconds: int = 900,
        timeout_seconds: float = 5.0,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], datetime] = utcnow,
    ):
        self.store = store
        self.dashboard_url = dashboard_url.rstrip("/")
        self.channels = {k: v for k, v in {"discord": discord_url, "slack": slack_url}.items() if v}
        self.rate_limit_max = rate_limit_max
        self.window = timedelta(seconds=rate_limit_window_seconds)
        self.timeout = timeout_seconds
        self.transport = transport
        self.clock = clock

    def incident_link(self, incident_id: int) -> str:
        return f"{self.dashboard_url}/incidents/{incident_id}"

    def send(self, req: AlertRequest) -> dict[str, str]:
        """Send to every configured channel. Returns {channel: status}."""
        outcome: dict[str, str] = {}
        if not self.channels:
            return outcome
        now = self.clock()
        link = self.incident_link(req.incident_id)

        with self.store.session() as s, httpx.Client(
            timeout=self.timeout, transport=self.transport
        ) as client:
            for channel, url in self.channels.items():
                sent_recently = s.execute(
                    select(func.count()).select_from(AlertLog).where(
                        AlertLog.table_key == req.table_key,
                        AlertLog.check_name == req.check_name,
                        AlertLog.channel == channel,
                        AlertLog.status == "sent",
                        AlertLog.created_at >= now - self.window,
                    )
                ).scalar_one()
                if sent_recently >= self.rate_limit_max:
                    status, error = "rate_limited", None
                    kind = "alert_suppressed"
                    note = (f"{channel} alert not sent: {sent_recently} alerts for this check "
                            f"in the last {int(self.window.total_seconds() // 60)} min")
                else:
                    try:
                        resp = client.post(url, json=PAYLOADS[channel](req, link))
                        resp.raise_for_status()
                        status, error, kind = "sent", None, "alert_sent"
                        note = f"{req.event} alert sent to {channel}"
                    except httpx.HTTPError as exc:
                        status, error, kind = "failed", str(exc)[:500], "alert_failed"
                        note = f"{channel} alert failed: {error}"
                        log.warning("alert to %s failed: %s", channel, exc)
                s.add(AlertLog(incident_id=req.incident_id, table_key=req.table_key,
                               check_name=req.check_name, channel=channel, event=req.event,
                               status=status, error=error, created_at=now))
                s.add(IncidentEvent(incident_id=req.incident_id, kind=kind, message=note,
                                    created_at=now))
                outcome[channel] = status
        return outcome
