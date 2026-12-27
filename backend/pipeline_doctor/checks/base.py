"""The interface every check implements."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Any, ClassVar

from pydantic import BaseModel, ConfigDict
from sqlalchemy import Column, Connection, Table

from pipeline_doctor.sources import naive_utc

if TYPE_CHECKING:
    from pipeline_doctor.config import CheckConfig, TableConfig


class Status(StrEnum):
    passed = "pass"
    failed = "fail"
    error = "error"
    skipped = "skipped"


@dataclass
class Metric:
    """One number recorded per run. lower/upper draw the expected band on the chart."""

    name: str
    value: float
    lower: float | None = None
    upper: float | None = None


@dataclass
class CheckResult:
    status: Status
    message: str
    observed: str | None = None
    expected: str | None = None
    metrics: list[Metric] = field(default_factory=list)
    sample_rows: list[dict[str, Any]] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def ok(cls, message: str, **kw: Any) -> CheckResult:
        return cls(Status.passed, message, **kw)

    @classmethod
    def fail(cls, message: str, **kw: Any) -> CheckResult:
        return cls(Status.failed, message, **kw)

    @classmethod
    def error(cls, message: str, **kw: Any) -> CheckResult:
        return cls(Status.error, message, **kw)


@dataclass(frozen=True)
class HistoryPoint:
    at: datetime
    value: float


HistoryFn = Callable[..., list[HistoryPoint]]


@dataclass
class CheckContext:
    conn: Connection
    table: Table
    table_config: TableConfig
    check_config: CheckConfig
    now: datetime
    history_fn: HistoryFn
    state: dict[str, Any]
    sample_limit: int = 10

    def history(
        self,
        metric: str,
        limit: int | None = None,
        since: datetime | None = None,
        include_failed: bool = False,
    ) -> list[HistoryPoint]:
        """Past values of a metric for this check, oldest first. Points from failed runs
        are left out unless include_failed is set (for robust baselines)."""
        return self.history_fn(metric, limit=limit, since=since, include_failed=include_failed)

    def column(self, name: str) -> Column:
        if name not in self.table.c:
            raise ColumnMissing(name, self.table.name)
        return self.table.c[name]

    def recent_filter(self, minutes: float | None, column: str | None = None):
        """WHERE clause that keeps rows from the last N minutes, or None for the whole table."""
        if not minutes:
            return None
        col_name = column or self.table_config.timestamp_column
        if not col_name:
            raise ValueError("recent_minutes needs the table's timestamp_column to be set")
        cutoff = naive_utc(self.now - timedelta(minutes=minutes))
        return self.column(col_name) >= cutoff


class ColumnMissing(KeyError):
    def __init__(self, column: str, table: str):
        super().__init__(column)
        self.column = column
        self.table = table

    def __str__(self) -> str:
        return f"column '{self.column}' not found in table '{self.table}'"


class CheckParams(BaseModel):
    """Base for each check's parameters. Unknown keys are rejected so typos surface early."""

    model_config = ConfigDict(extra="forbid")


class Check(ABC):
    type: ClassVar[str]
    Params: ClassVar[type[CheckParams]] = CheckParams

    def __init__(self, params: CheckParams):
        self.params = params

    @abstractmethod
    def run(self, ctx: CheckContext) -> CheckResult:
        """Query the table and return a result. Raise on unexpected errors; the runner
        turns exceptions into an ``error`` result."""
