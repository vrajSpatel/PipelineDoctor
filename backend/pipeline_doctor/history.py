"""Reading metric history and per-check state from the metadata store."""

from __future__ import annotations

import copy
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from pipeline_doctor.checks.base import HistoryPoint
from pipeline_doctor.models import CheckState, MetricPoint


def load_history(
    session: Session,
    table_key: str,
    check_name: str,
    metric: str,
    limit: int | None = None,
    since: datetime | None = None,
    include_failed: bool = False,
) -> list[HistoryPoint]:
    """Past values, oldest first.

    Points recorded while the check was failing are left out by default. Otherwise a
    long outage would slowly become the new "normal" and the incident would close
    itself while the data is still broken.
    """
    stmt = select(MetricPoint.observed_at, MetricPoint.value).where(
        MetricPoint.table_key == table_key,
        MetricPoint.check_name == check_name,
        MetricPoint.metric == metric,
    )
    if not include_failed:
        stmt = stmt.where(MetricPoint.status == "pass")
    if since is not None:
        stmt = stmt.where(MetricPoint.observed_at >= since)
    stmt = stmt.order_by(MetricPoint.observed_at.desc(), MetricPoint.id.desc())
    if limit is not None:
        stmt = stmt.limit(limit)
    rows = session.execute(stmt).all()
    return [HistoryPoint(at=r[0], value=r[1]) for r in reversed(rows)]


def get_state(session: Session, table_key: str, check_name: str) -> dict[str, Any]:
    row = session.execute(
        select(CheckState).where(
            CheckState.table_key == table_key, CheckState.check_name == check_name
        )
    ).scalar_one_or_none()
    return copy.deepcopy(row.state) if row and row.state else {}


def save_state(session: Session, table_key: str, check_name: str, state: dict[str, Any]) -> None:
    row = session.execute(
        select(CheckState).where(
            CheckState.table_key == table_key, CheckState.check_name == check_name
        )
    ).scalar_one_or_none()
    if row is None:
        session.add(CheckState(table_key=table_key, check_name=check_name, state=state))
    else:
        row.state = copy.deepcopy(state)
