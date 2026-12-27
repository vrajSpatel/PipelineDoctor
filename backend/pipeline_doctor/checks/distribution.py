"""Distribution: are the values themselves still normal?

Distribution answers "do the values look like they usually do?". Rows can be
fresh, complete and unique and still be wrong: prices suddenly ten times
higher, or a category the business never sells.

* Numeric columns: mean, min and max are recorded every run. The mean is compared
  with its recent history (z-score) and min/max can have hard bounds.
* Low-cardinality text columns (status, category, country): any value not seen
  before is flagged. Known values come from ``allowed_values`` in the YAML, or are
  learned from the whole table on the first run.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict
from sqlalchemy import distinct, func, select

from pipeline_doctor import anomaly
from pipeline_doctor.checks import register_check
from pipeline_doctor.checks.base import Check, CheckContext, CheckParams, CheckResult, Metric
from pipeline_doctor.sources import json_safe, row_to_dict


class Bounds(BaseModel):
    model_config = ConfigDict(extra="forbid")
    min: float | None = None
    max: float | None = None


class DistributionParams(CheckParams):
    numeric_columns: list[str] = []
    category_columns: list[str] = []
    allowed_values: dict[str, list[str]] = {}
    bounds: dict[str, Bounds] = {}
    recent_minutes: float | None = None
    zscore_threshold: float = 4.0
    # Smallest spread assumed for a column's mean, as a share of the mean. Means over
    # overlapping time windows barely move from run to run, so their measured spread
    # is far too small and any hiccup (like a 2-minute pause) looks like a shift.
    min_relative_spread: float = 0.05
    history_runs: int = 14
    min_history: int = 5
    max_distinct: int = 50


@register_check
class DistributionCheck(Check):
    type = "distribution"
    Params = DistributionParams
    params: DistributionParams

    def run(self, ctx: CheckContext) -> CheckResult:
        p = self.params
        where = ctx.recent_filter(p.recent_minutes)
        scope = f"last {p.recent_minutes:g} min" if p.recent_minutes else "whole table"
        metrics: list[Metric] = []
        problems: list[str] = []
        observed: list[str] = []
        details: dict = {"scope": scope, "numeric": {}, "categories": {}}
        sample_filters = []

        for name in p.numeric_columns:
            col = ctx.column(name)
            stmt = select(func.avg(col), func.min(col), func.max(col)).select_from(ctx.table)
            if where is not None:
                stmt = stmt.where(where)
            mean, lo, hi = ctx.conn.execute(stmt).one()
            if mean is None:
                observed.append(f"{name}: no values")
                continue
            mean, lo, hi = float(mean), float(lo), float(hi)
            hist = [h.value for h in ctx.history(f"{name}.mean", limit=p.history_runs)]
            ev = anomaly.zscore(mean, hist, threshold=p.zscore_threshold,
                                min_history=p.min_history, rel_std_floor=p.min_relative_spread)
            metrics.append(Metric(f"{name}.mean", mean, ev.lower, ev.upper))
            b = p.bounds.get(name, Bounds())
            metrics.append(Metric(f"{name}.min", lo, b.min, None))
            metrics.append(Metric(f"{name}.max", hi, None, b.max))
            details["numeric"][name] = {"mean": mean, "min": lo, "max": hi, "z": ev.score}
            observed.append(f"{name}: mean {mean:.2f}, min {lo:g}, max {hi:g}")
            if ev.is_anomaly:
                problems.append(f"{name} mean shifted: {ev.reason}")
            if b.min is not None and lo < b.min:
                problems.append(f"{name} min {lo:g} below {b.min:g}")
                sample_filters.append(col < b.min)
            if b.max is not None and hi > b.max:
                problems.append(f"{name} max {hi:g} above {b.max:g}")
                sample_filters.append(col > b.max)

        known_state = ctx.state.setdefault("known_values", {})
        for name in p.category_columns:
            col = ctx.column(name)
            if name in p.allowed_values:
                known = set(p.allowed_values[name])
            elif name in known_state:
                known = set(known_state[name])
            else:
                learned = ctx.conn.execute(
                    select(distinct(col)).where(col.is_not(None)).limit(p.max_distinct + 1)
                ).scalars().all()
                if len(learned) > p.max_distinct:
                    return CheckResult.error(
                        f"{name} has more than {p.max_distinct} distinct values; "
                        "it is not a low-cardinality column (list allowed_values instead)"
                    )
                known = {str(json_safe(v)) for v in learned}
                known_state[name] = sorted(known)

            stmt = select(col).where(col.is_not(None)).group_by(col)
            if where is not None:
                stmt = stmt.where(where)
            seen = {str(json_safe(v)) for v in ctx.conn.execute(stmt).scalars().all()}
            unseen = sorted(seen - known)
            metrics.append(Metric(f"{name}.unseen_values", len(unseen), 0, 0))
            details["categories"][name] = {"known": sorted(known), "unseen": unseen}
            if unseen:
                problems.append(f"{name} has unseen values: {', '.join(unseen[:10])}")
                sample_filters.append(col.in_(unseen))
                observed.append(f"{name}: {len(unseen)} unseen value(s)")
            else:
                observed.append(f"{name}: {len(seen)} known values")

        expected = "values in their usual range; no unseen categories"
        if not problems:
            return CheckResult.ok(f"distribution normal ({scope})", observed="; ".join(observed),
                                  expected=expected, metrics=metrics, details=details)

        rows = []
        if sample_filters:
            from sqlalchemy import or_

            stmt = select(ctx.table).where(or_(*sample_filters))
            if where is not None:
                stmt = stmt.where(where)
            rows = [row_to_dict(r) for r in ctx.conn.execute(stmt.limit(ctx.sample_limit))]
        return CheckResult.fail("; ".join(problems), observed="; ".join(observed),
                                expected=expected, metrics=metrics, details=details,
                                sample_rows=rows)
