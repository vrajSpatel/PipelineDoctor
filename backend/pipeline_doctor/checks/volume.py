"""Volume: did the latest load bring the usual number of rows?

Volume answers "did we get roughly as much data as normal?". A load that is
suddenly much smaller (an upstream filter broke) or much larger (rows written
twice) is a common sign of a broken pipeline.

What gets counted:
* ``batch_column`` set: rows in the latest load, i.e. rows where batch_column = max(batch_column)
* ``window_minutes`` set: rows whose timestamp is in the last N minutes
* neither: the whole table

How the count is judged (``method``):
* ``fixed``: min_rows / max_rows
* ``zscore``: compared with the last ``history_runs`` runs
* ``day_of_week``: compared with the same weekday and hour in earlier weeks, falling back
  to the z-score while there are not enough weeks of history yet
"""

from __future__ import annotations

from datetime import timedelta
from typing import Literal

from pydantic import model_validator
from sqlalchemy import func, select

from pipeline_doctor import anomaly
from pipeline_doctor.checks import register_check
from pipeline_doctor.checks.base import (
    Check,
    CheckContext,
    CheckParams,
    CheckResult,
    Metric,
    Status,
)
from pipeline_doctor.sources import json_safe

METRIC = "row_count"


class VolumeParams(CheckParams):
    method: Literal["fixed", "zscore", "day_of_week"] = "zscore"
    batch_column: str | None = None
    window_minutes: float | None = None
    timestamp_column: str | None = None
    min_rows: float | None = None
    max_rows: float | None = None
    zscore_threshold: float = 3.0
    history_runs: int = 14
    min_history: int = 5
    min_weeks: int = 3
    history_days: int = 35
    # Smallest spread the day-of-week baseline will assume, as a share of the usual
    # value. 3 to 5 weekly samples often underestimate the real spread; see
    # INTERVIEW_NOTES.md for how 0.10 was chosen with the backtest.
    min_relative_spread: float = 0.10
    timezone: str = "UTC"

    @model_validator(mode="after")
    def _check(self) -> VolumeParams:
        if self.method == "fixed" and self.min_rows is None and self.max_rows is None:
            raise ValueError("method 'fixed' needs min_rows and/or max_rows")
        if self.batch_column and self.window_minutes:
            raise ValueError("use either batch_column or window_minutes, not both")
        return self


@register_check
class VolumeCheck(Check):
    type = "volume"
    Params = VolumeParams
    params: VolumeParams

    def _count(self, ctx: CheckContext) -> tuple[int, dict]:
        p = self.params
        if p.batch_column:
            col = ctx.column(p.batch_column)
            latest = ctx.conn.execute(select(func.max(col))).scalar()
            if latest is None:
                return 0, {"scope": "latest load", "batch": None}
            count = ctx.conn.execute(
                select(func.count()).select_from(ctx.table).where(col == latest)
            ).scalar_one()
            return int(count), {"scope": "latest load", "batch": json_safe(latest)}
        if p.window_minutes:
            where = ctx.recent_filter(p.window_minutes, p.timestamp_column)
            count = ctx.conn.execute(
                select(func.count()).select_from(ctx.table).where(where)
            ).scalar_one()
            return int(count), {"scope": f"last {p.window_minutes:g} min"}
        count = ctx.conn.execute(select(func.count()).select_from(ctx.table)).scalar_one()
        return int(count), {"scope": "whole table"}

    def _evaluate(self, ctx: CheckContext, count: int) -> anomaly.Evaluation:
        p = self.params
        if p.method == "fixed":
            return anomaly.fixed_threshold(count, p.min_rows, p.max_rows)

        recent = [h.value for h in ctx.history(METRIC, limit=p.history_runs)]
        z = anomaly.zscore(
            count, recent, threshold=p.zscore_threshold, min_history=p.min_history,
            abs_std_floor=1.0, count_data=True,
        )
        if p.method == "zscore":
            return z

        since = ctx.now - timedelta(days=p.history_days)
        # The day-of-week baseline uses median/MAD, so it can take every past point,
        # failed runs included, without an old outage becoming "normal".
        hist = [(h.at, h.value) for h in ctx.history(METRIC, since=since, include_failed=True)]
        dow = anomaly.day_of_week_baseline(
            count, ctx.now, hist, threshold=p.zscore_threshold, min_weeks=p.min_weeks,
            rel_std_floor=p.min_relative_spread, timezone=p.timezone,
        )
        if dow.insufficient_history:
            return anomaly.Evaluation(
                "zscore (fallback)", z.is_anomaly, f"{z.reason}; day-of-week: {dow.reason}",
                z.expected, z.lower, z.upper, z.score, z.insufficient_history,
            )
        return dow

    def run(self, ctx: CheckContext) -> CheckResult:
        count, scope = self._count(ctx)

        # When the check runs faster than the pipeline loads, the same batch would be
        # counted twice and shrink the baseline's spread. Reuse the previous verdict.
        if self.params.batch_column and scope.get("batch") is not None:
            last = ctx.state.get("last_result")
            if last and last.get("batch") == scope["batch"]:
                return CheckResult(
                    status=Status(last["status"]), message=last["message"] + " (same load as last run)",
                    observed=last["observed"], expected=last["expected"],
                    details={**scope, "method": last.get("method"), "repeat": True},
                )

        ev = self._evaluate(ctx, count)
        if self.params.method != "fixed":
            bounds_ev = anomaly.fixed_threshold(count, self.params.min_rows, self.params.max_rows)
            if bounds_ev.is_anomaly:
                ev = anomaly.Evaluation(ev.method, True, bounds_ev.reason, ev.expected,
                                        ev.lower, ev.upper, ev.score)

        lower = max(ev.lower, 0.0) if ev.lower is not None else None
        metric = Metric(METRIC, float(count), lower=lower, upper=ev.upper)
        if ev.lower is not None or ev.upper is not None:
            lo = f"{lower:.0f}" if lower is not None else "-inf"
            hi = f"{ev.upper:.0f}" if ev.upper is not None else "inf"
            expected = f"{lo} to {hi} rows"
        else:
            expected = "learning baseline"
        observed = f"{count} rows ({scope['scope']})"
        details = {**scope, "method": ev.method, "score": ev.score, "reason": ev.reason}

        if ev.is_anomaly:
            result = CheckResult.fail(
                f"unusual volume: {ev.reason}", observed=observed, expected=expected,
                metrics=[metric], details=details,
            )
        else:
            result = CheckResult.ok(
                f"{count} rows, {ev.reason}", observed=observed, expected=expected,
                metrics=[metric], details=details,
            )

        if self.params.batch_column:
            ctx.state["last_result"] = {
                "batch": scope.get("batch"), "status": result.status.value,
                "message": result.message, "observed": observed, "expected": expected,
                "method": ev.method,
            }
        return result
