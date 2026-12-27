"""Uniqueness: the same key appearing more than once.

Uniqueness answers "is each record there exactly once?". Raw landing tables
often have no primary key constraint, so a retried load can insert the same
order twice and double the revenue in every report built on top of it.
"""

from __future__ import annotations

from sqlalchemy import func, select, tuple_

from pipeline_doctor.checks import register_check
from pipeline_doctor.checks.base import Check, CheckContext, CheckParams, CheckResult, Metric
from pipeline_doctor.sources import row_to_dict


class UniquenessParams(CheckParams):
    columns: list[str]
    recent_minutes: float | None = None
    max_duplicates: int = 0


@register_check
class UniquenessCheck(Check):
    type = "uniqueness"
    Params = UniquenessParams
    params: UniquenessParams

    def run(self, ctx: CheckContext) -> CheckResult:
        p = self.params
        cols = [ctx.column(n) for n in p.columns]
        where = ctx.recent_filter(p.recent_minutes)

        groups = select(*cols, func.count().label("n")).select_from(ctx.table)
        if where is not None:
            groups = groups.where(where)
        dupes = groups.group_by(*cols).having(func.count() > 1).subquery()

        summary = select(
            func.count().label("keys"), func.coalesce(func.sum(dupes.c.n), 0).label("rows")
        ).select_from(dupes)
        dup_keys, dup_rows = ctx.conn.execute(summary).one()
        dup_keys, dup_rows = int(dup_keys or 0), int(dup_rows or 0)
        extra_rows = dup_rows - dup_keys
        key_label = ", ".join(p.columns)
        metric = Metric("duplicate_keys", dup_keys, lower=0, upper=p.max_duplicates)
        observed = f"{dup_keys} duplicated keys ({extra_rows} extra rows)"
        expected = f"at most {p.max_duplicates} duplicated keys on ({key_label})"

        if dup_keys <= p.max_duplicates:
            return CheckResult.ok(f"{key_label} is unique", observed=observed,
                                  expected=expected, metrics=[metric])

        # Fetch a few duplicated keys first, then their rows. Two small queries work on
        # every dialect (MySQL rejects LIMIT inside an IN subquery).
        keys = ctx.conn.execute(
            select(*[dupes.c[n] for n in p.columns]).limit(ctx.sample_limit)
        ).fetchall()
        if len(cols) == 1:
            match = cols[0].in_([k[0] for k in keys])
        else:
            match = tuple_(*cols).in_([tuple(k) for k in keys])
        sample_stmt = select(ctx.table).where(match)
        if where is not None:
            sample_stmt = sample_stmt.where(where)
        sample_stmt = sample_stmt.order_by(*cols).limit(ctx.sample_limit)
        rows = ctx.conn.execute(sample_stmt).fetchall()
        return CheckResult.fail(
            f"{dup_keys} duplicate values of ({key_label})",
            observed=observed, expected=expected, metrics=[metric],
            details={"duplicate_keys": dup_keys, "extra_rows": extra_rows},
            sample_rows=[row_to_dict(r) for r in rows],
        )
