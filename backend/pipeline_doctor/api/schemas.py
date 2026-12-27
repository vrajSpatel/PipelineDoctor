"""Response models for the REST API."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class CheckStatus(BaseModel):
    name: str
    type: str
    severity: str
    description: str | None = None
    status: str  # pass / fail / error / skipped / unknown
    message: str | None = None
    observed: str | None = None
    expected: str | None = None
    last_run_at: datetime | None = None
    duration_ms: float | None = None


class TableSummary(BaseModel):
    key: str
    datasource: str
    table: str
    schema_name: str | None = None
    description: str | None = None
    owner: str | None = None
    health: str  # green / yellow / red / unknown
    last_run_at: datetime | None = None
    next_run_at: datetime | None = None
    schedule_seconds: int
    open_incidents: int
    checks: list[CheckStatus]


class MetricSeriesInfo(BaseModel):
    check_name: str
    metric: str


class TableDetail(TableSummary):
    timestamp_column: str | None = None
    sensitive_columns: list[str] = []
    metrics: list[MetricSeriesInfo] = []
    raw_yaml: str = ""


class MetricPointOut(BaseModel):
    at: datetime
    value: float
    lower: float | None = None
    upper: float | None = None
    status: str


class MetricSeries(BaseModel):
    check_name: str
    metric: str
    points: list[MetricPointOut]


class CheckRunOut(ORM):
    id: int
    check_name: str
    check_type: str
    severity: str
    status: str
    message: str
    observed: str | None = None
    expected: str | None = None
    started_at: datetime
    duration_ms: float


class IncidentEventOut(ORM):
    id: int
    kind: str
    message: str
    created_at: datetime


class IncidentOut(ORM):
    id: int
    table_key: str
    check_name: str
    check_type: str
    severity: str
    status: str
    title: str
    message: str
    observed: str | None = None
    expected: str | None = None
    failure_count: int
    opened_at: datetime
    last_failed_at: datetime
    acknowledged_at: datetime | None = None
    acknowledged_by: str | None = None
    resolved_at: datetime | None = None
    resolved_by: str | None = None


class IncidentDetail(IncidentOut):
    details: dict[str, Any] = {}
    sample_rows: list[dict[str, Any]] = []
    events: list[IncidentEventOut] = []
    dashboard_link: str = ""


class ActionBody(BaseModel):
    by: str = "dashboard"


class RunOutcomeOut(BaseModel):
    check_name: str
    check_type: str
    status: str
    message: str
    duration_ms: float


class ConfigTable(BaseModel):
    key: str
    datasource: str
    checks: int
    raw_yaml: str


class ConfigDatasource(BaseModel):
    name: str
    url: str
    description: str | None = None


class ConfigOut(BaseModel):
    path: str
    datasources: list[ConfigDatasource]
    tables: list[ConfigTable]
    check_types: list[str]


class Summary(BaseModel):
    tables: int
    green: int
    yellow: int
    red: int
    unknown: int
    open_incidents: int
    acknowledged_incidents: int
