"""Completeness: how many values are missing (NULL) in important columns.

Completeness answers "is the data all there?". The null rate is the share of
rows where a column is NULL. The check fails if the rate is above a fixed
threshold, or if it jumped well above its recent average (a column that is
normally 1% empty suddenly being 30% empty is a problem even under a loose limit).
"""

from __future__ import annotations

import statistics

from sqlalchemy import func, or_, select

from pipeline_doctor.checks import register_check
from pipeline_doctor.checks.base import Check, CheckContext, CheckParams, CheckResult, Metric
from pipeline_doctor.sources import row_to_dict


class CompletenessParams(CheckParams):
    columns: list[str]
    max_null_rate: float = 0.05
    thresholds: dict[str, float] = {}
    max_increase: float | None = None
    history_runs: int = 14
    recent_minutes: float | None = None


@register_check
class CompletenessCheck(Check):
    type = "completeness"
    Params = CompletenessParams
    params: CompletenessParams

    def run(self, ctx: CheckContext) -> CheckResult:
        p = self.params
        cols = [ctx.column(name) for name in p.columns]
        where = ctx.recent_filter(p.recent_minutes)

        stmt = select(func.count(), *[func.count(c) for c in cols]).select_from(ctx.table)
        if where is not None:
            stmt = stmt.where(where)
        total, *non_null = ctx.conn.execute(stmt).one()
        scope = f"last {p.recent_minutes:g} min" if p.recent_minutes else "whole table"

        if not total:
            return CheckResult.ok(f"no rows in scope ({scope})", observed="0 rows",
                                  details={"scope": scope})

        metrics, failures, rates = [], [], {}
        for name, nn in zip(p.columns, non_null, strict=True):
            rate = 1.0 - (nn / total)
            rates[name] = round(rate, 4)
            limit = p.thresholds.get(name, p.max_null_rate)
            metric_name = f"null_rate.{name}"
            upper = limit
            reason = None
            if rate > limit:
                reason = f"{name} null rate {rate:.1%} > {limit:.1%}"
            if p.max_increase is not None:
                hist = [h.value for h in ctx.history(metric_name, limit=p.history_runs)]
                if hist:
                    avg = statistics.fmean(hist)
                    upper = min(limit, avg + p.max_increase)
                    if reason is None and rate > avg + p.max_increase:
                        reason = (f"{name} null rate jumped to {rate:.1%} "
                                  f"(recent average {avg:.1%})")
            metrics.append(Metric(metric_name, round(rate, 6), lower=0.0, upper=upper))
            if reason:
                failures.append((name, reason))

        observed = ", ".join(f"{k}: {v:.1%}" for k, v in rates.items())
        expected = ", ".join(
            f"{n} <= {p.thresholds.get(n, p.max_null_rate):.1%}" for n in p.columns
        )
        details = {"scope": scope, "rows": int(total), "null_rates": rates}
        if not failures:
            return CheckResult.ok(f"null rates OK ({scope}, {total} rows)", observed=observed,
                                  expected=expected, metrics=metrics, details=details)

        bad_cols = [ctx.column(n) for n, _ in failures]
        sample_stmt = select(ctx.table).where(or_(*[c.is_(None) for c in bad_cols]))
        if where is not None:
            sample_stmt = sample_stmt.where(where)
        rows = ctx.conn.execute(sample_stmt.limit(ctx.sample_limit)).fetchall()
        return CheckResult.fail(
            "; ".join(r for _, r in failures), observed=observed, expected=expected,
            metrics=metrics, details=details, sample_rows=[row_to_dict(r) for r in rows],
        )
