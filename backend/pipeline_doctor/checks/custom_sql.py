"""Custom SQL: any query that should return zero rows.

For business rules the built-in checks do not cover, for example
``SELECT * FROM orders WHERE amount < 0`` or "every order has a customer".
The query runs as written on the datasource, so it can use that database's
own SQL dialect.
"""

from __future__ import annotations

from sqlalchemy import text

from pipeline_doctor.checks import register_check
from pipeline_doctor.checks.base import Check, CheckContext, CheckParams, CheckResult, Metric
from pipeline_doctor.sources import row_to_dict


class CustomSqlParams(CheckParams):
    sql: str
    max_rows: int = 0


@register_check
class CustomSqlCheck(Check):
    type = "custom_sql"
    Params = CustomSqlParams
    params: CustomSqlParams

    def run(self, ctx: CheckContext) -> CheckResult:
        p = self.params
        result = ctx.conn.execute(text(p.sql))
        rows = result.fetchmany(max(ctx.sample_limit, p.max_rows + 1))
        # Count the rest without holding them all in memory.
        extra = sum(1 for _ in result)
        total = len(rows) + extra
        metric = Metric("violating_rows", total, 0, p.max_rows)
        observed = f"{total} row(s) returned"
        expected = f"at most {p.max_rows} row(s)"
        if total > p.max_rows:
            return CheckResult.fail(
                f"custom rule violated by {total} row(s)", observed=observed,
                expected=expected, metrics=[metric],
                sample_rows=[row_to_dict(r) for r in rows[: ctx.sample_limit]],
                details={"sql": p.sql},
            )
        return CheckResult.ok("custom rule holds", observed=observed, expected=expected,
                              metrics=[metric], details={"sql": p.sql})
