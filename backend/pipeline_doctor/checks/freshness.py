"""Freshness: how long ago the table last received data.

Freshness answers "is this data up to date?". It looks at the newest value of a
timestamp column (for example ``max(updated_at)``) and fails when that is older
than the allowed age.
"""

from __future__ import annotations

from sqlalchemy import func, select

from pipeline_doctor.checks import register_check
from pipeline_doctor.checks.base import Check, CheckContext, CheckParams, CheckResult, Metric
from pipeline_doctor.sources import to_utc


class FreshnessParams(CheckParams):
    column: str | None = None
    max_age_minutes: float


@register_check
class FreshnessCheck(Check):
    type = "freshness"
    Params = FreshnessParams
    params: FreshnessParams

    def run(self, ctx: CheckContext) -> CheckResult:
        col_name = self.params.column or ctx.table_config.timestamp_column
        if not col_name:
            return CheckResult.error("set 'column' on the check or 'timestamp_column' on the table")
        col = ctx.column(col_name)
        latest = to_utc(ctx.conn.execute(select(func.max(col))).scalar())
        limit = self.params.max_age_minutes
        expected = f"newest {col_name} within {limit:g} min"

        if latest is None:
            return CheckResult.fail(
                f"table has no rows with {col_name}", observed="no rows", expected=expected
            )

        age_min = max((ctx.now - latest).total_seconds() / 60.0, 0.0)
        metric = Metric("age_minutes", round(age_min, 3), lower=0.0, upper=limit)
        observed = f"newest {col_name} is {age_min:.1f} min old ({latest:%Y-%m-%d %H:%M:%S} UTC)"
        details = {"latest": latest.isoformat(), "age_minutes": round(age_min, 3)}
        if age_min > limit:
            return CheckResult.fail(
                f"data is stale: last {col_name} was {age_min:.1f} min ago (limit {limit:g})",
                observed=observed, expected=expected, metrics=[metric], details=details,
            )
        return CheckResult.ok(
            f"fresh: {age_min:.1f} min old", observed=observed, expected=expected,
            metrics=[metric], details=details,
        )
