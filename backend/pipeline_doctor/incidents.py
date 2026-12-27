"""Incident lifecycle.

    open -> acknowledged -> resolved   (or straight from open to resolved)

* A failing check with no active incident opens one (and sends an "opened" alert).
* While an incident is open or acknowledged, repeat failures of the same check attach
  to it: the failure count goes up and the latest observed value and sample replace
  the old ones. No new alert.
* The first passing run resolves it automatically (and sends a "resolved" alert).
* Someone can also acknowledge ("I'm on it") or resolve it by hand from the dashboard.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pipeline_doctor.checks.base import CheckResult, Status
from pipeline_doctor.models import Incident, IncidentEvent

ACTIVE = ("open", "acknowledged")
MASK = "***"


class IncidentStateError(ValueError):
    pass


@dataclass(frozen=True)
class AlertRequest:
    incident_id: int
    event: str  # "opened" or "resolved"
    table_key: str
    check_name: str
    check_type: str
    severity: str
    title: str
    message: str
    observed: str | None
    expected: str | None


def mask_rows(rows: list[dict[str, Any]], sensitive: list[str]) -> list[dict[str, Any]]:
    """Replace the value of every sensitive column with *** before it is stored."""
    if not sensitive:
        return rows
    hidden = {s.lower() for s in sensitive}
    return [
        {k: (MASK if k.lower() in hidden and v is not None else v) for k, v in row.items()}
        for row in rows
    ]


def find_active(session: Session, table_key: str, check_name: str) -> Incident | None:
    return session.execute(
        select(Incident)
        .where(
            Incident.table_key == table_key,
            Incident.check_name == check_name,
            Incident.status.in_(ACTIVE),
        )
        .order_by(Incident.id.desc())
        .limit(1)
    ).scalar_one_or_none()


def _title(check_type: str, table_key: str, result: CheckResult) -> str:
    prefix = "Check error" if result.status == Status.error else f"{check_type} failed"
    text = f"{prefix} on {table_key}: {result.message}"
    return text if len(text) <= 240 else text[:237] + "..."


def _alert(incident: Incident, event: str) -> AlertRequest:
    return AlertRequest(
        incident_id=incident.id, event=event, table_key=incident.table_key,
        check_name=incident.check_name, check_type=incident.check_type,
        severity=incident.severity, title=incident.title, message=incident.message,
        observed=incident.observed, expected=incident.expected,
    )


def process_result(
    session: Session,
    *,
    table_key: str,
    check_name: str,
    check_type: str,
    severity: str,
    result: CheckResult,
    now: datetime,
    sensitive_columns: list[str],
    mask_sensitive: bool,
    sample_limit: int,
) -> AlertRequest | None:
    if result.status == Status.skipped:
        return None

    incident = find_active(session, table_key, check_name)
    failing = result.status in (Status.failed, Status.error)

    if failing:
        sample = result.sample_rows[:sample_limit]
        if mask_sensitive:
            sample = mask_rows(sample, sensitive_columns)
        if incident is not None:
            incident.failure_count += 1
            incident.last_failed_at = now
            incident.message = result.message
            incident.observed = result.observed
            incident.expected = result.expected
            incident.details = result.details
            if sample:
                incident.sample_rows = sample
            return None

        incident = Incident(
            table_key=table_key, check_name=check_name, check_type=check_type,
            severity="critical" if result.status == Status.error else severity,
            status="open", title=_title(check_type, table_key, result),
            message=result.message, observed=result.observed, expected=result.expected,
            details=result.details, sample_rows=sample, failure_count=1,
            opened_at=now, last_failed_at=now,
        )
        session.add(incident)
        session.flush()
        session.add(IncidentEvent(incident_id=incident.id, kind="opened",
                                  message=result.message, created_at=now))
        return _alert(incident, "opened")

    if incident is not None:
        incident.status = "resolved"
        incident.resolved_at = now
        incident.resolved_by = "auto"
        session.add(IncidentEvent(incident_id=incident.id, kind="resolved",
                                  message=f"check passed again: {result.message}",
                                  created_at=now))
        return _alert(incident, "resolved")
    return None


def acknowledge(session: Session, incident: Incident, by: str, now: datetime) -> None:
    if incident.status != "open":
        raise IncidentStateError(f"cannot acknowledge an incident that is {incident.status}")
    incident.status = "acknowledged"
    incident.acknowledged_at = now
    incident.acknowledged_by = by
    session.add(IncidentEvent(incident_id=incident.id, kind="acknowledged",
                              message=f"acknowledged by {by}", created_at=now))


def resolve(session: Session, incident: Incident, by: str, now: datetime) -> AlertRequest:
    if incident.status not in ACTIVE:
        raise IncidentStateError("incident is already resolved")
    incident.status = "resolved"
    incident.resolved_at = now
    incident.resolved_by = by
    session.add(IncidentEvent(incident_id=incident.id, kind="resolved",
                              message=f"resolved by {by}", created_at=now))
    return _alert(incident, "resolved")
