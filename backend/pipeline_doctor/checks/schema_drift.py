"""Schema drift: columns added, removed, renamed or retyped since the accepted snapshot.

Schema drift means the shape of the table changed. Downstream code that reads
``channel`` breaks the moment someone renames it to ``sales_channel``, so this
check keeps a baseline snapshot of the columns and fails while the live table
differs from it. A change that was intended is accepted from the dashboard (or
POST /api/tables/{key}/checks/{name}/accept-schema), which makes the live
schema the new baseline.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Table

from pipeline_doctor.checks import register_check
from pipeline_doctor.checks.base import Check, CheckContext, CheckParams, CheckResult, Metric


class SchemaDriftParams(CheckParams):
    ignore_columns: list[str] = []
    allow_added: bool = False


def column_snapshot(table: Table, dialect: Any) -> list[dict[str, str]]:
    cols = []
    for col in table.columns:
        try:
            type_name = col.type.compile(dialect=dialect)
        except Exception:  # some dialect specific types cannot compile
            type_name = type(col.type).__name__
        cols.append({"name": col.name, "type": type_name.upper()})
    return cols


def diff_schemas(
    baseline: list[dict[str, str]], current: list[dict[str, str]]
) -> dict[str, list[Any]]:
    base_pos = {c["name"]: i for i, c in enumerate(baseline)}
    cur_pos = {c["name"]: i for i, c in enumerate(current)}
    base_type = {c["name"]: c["type"] for c in baseline}
    cur_type = {c["name"]: c["type"] for c in current}

    removed = [n for n in base_pos if n not in cur_pos]
    added = [n for n in cur_pos if n not in base_pos]
    type_changed = [
        {"column": n, "from": base_type[n], "to": cur_type[n]}
        for n in base_pos
        if n in cur_pos and base_type[n] != cur_type[n]
    ]

    # A rename shows up as one column removed and one added. Pair them when the type
    # matches and either the position matches or it is the only possible pair.
    renamed = []
    for old in list(removed):
        same_type = [new for new in added if cur_type[new] == base_type[old]]
        match = next((new for new in same_type if cur_pos[new] == base_pos[old]), None)
        if match is None and len(same_type) == 1 and len(removed) == 1:
            match = same_type[0]
        if match is not None:
            renamed.append({"from": old, "to": match})
            removed.remove(old)
            added.remove(match)

    return {"added": added, "removed": removed, "renamed": renamed, "type_changed": type_changed}


def describe_diff(diff: dict[str, list[Any]]) -> str:
    parts = []
    if diff["removed"]:
        parts.append("removed " + ", ".join(diff["removed"]))
    if diff["added"]:
        parts.append("added " + ", ".join(diff["added"]))
    for r in diff["renamed"]:
        parts.append(f"renamed {r['from']} -> {r['to']}")
    for t in diff["type_changed"]:
        parts.append(f"{t['column']} type {t['from']} -> {t['to']}")
    return "; ".join(parts)


@register_check
class SchemaDriftCheck(Check):
    type = "schema_drift"
    Params = SchemaDriftParams
    params: SchemaDriftParams

    def run(self, ctx: CheckContext) -> CheckResult:
        ignore = set(self.params.ignore_columns)
        current = [
            c for c in column_snapshot(ctx.table, ctx.conn.dialect) if c["name"] not in ignore
        ]
        ctx.state["current"] = current

        baseline = ctx.state.get("baseline")
        if not baseline:
            ctx.state["baseline"] = current
            ctx.state["baseline_at"] = ctx.now.isoformat()
            return CheckResult.ok(
                f"baseline captured ({len(current)} columns)",
                observed=f"{len(current)} columns", expected="baseline captured",
                metrics=[Metric("column_count", len(current))],
                details={"columns": current},
            )

        diff = diff_schemas(baseline, current)
        if self.params.allow_added:
            diff["added"] = []
        changes = sum(len(v) for v in diff.values())
        metrics = [Metric("column_count", len(current)), Metric("schema_changes", changes, 0, 0)]
        since = ctx.state.get("baseline_at")
        if since:
            since = datetime.fromisoformat(since).strftime("%Y-%m-%d %H:%M UTC")
        expected = f"{len(baseline)} columns, same as the baseline from {since or 'the first run'}"
        details = {"diff": diff, "baseline": baseline, "current": current}

        if changes:
            text = describe_diff(diff)
            return CheckResult.fail(
                f"schema changed: {text}", observed=text, expected=expected,
                metrics=metrics, details=details,
            )
        return CheckResult.ok(
            "schema matches baseline", observed=f"{len(current)} columns, no changes",
            expected=expected, metrics=metrics, details=details,
        )
