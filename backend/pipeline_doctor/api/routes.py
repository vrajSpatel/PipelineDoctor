"""REST endpoints used by the dashboard (and handy with curl)."""

from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from pipeline_doctor.api import schemas as S
from pipeline_doctor.checks import check_types
from pipeline_doctor.config import TableConfig, redact_url
from pipeline_doctor.incidents import IncidentStateError, acknowledge, resolve
from pipeline_doctor.models import CheckRun, Incident, MetricPoint, utcnow
from pipeline_doctor.runner import AVAILABILITY_CHECK, AVAILABILITY_TYPE

router = APIRouter(prefix="/api")


def ctx(request: Request):
    return request.app.state.ctx


def health_of(checks: list[S.CheckStatus]) -> str:
    """red: a critical check fails or a check cannot run. yellow: only warning-level
    checks fail. green: everything passes. unknown: nothing has run yet."""
    ran = [c for c in checks if c.status != "unknown"]
    if not ran:
        return "unknown"
    if any(c.status == "error" or (c.status == "fail" and c.severity == "critical") for c in ran):
        return "red"
    if any(c.status == "fail" for c in ran):
        return "yellow"
    return "green"


def _latest_runs(session, table_key: str | None = None) -> dict[tuple[str, str], CheckRun]:
    latest = select(func.max(CheckRun.id).label("id")).group_by(
        CheckRun.table_key, CheckRun.check_name
    )
    if table_key:
        latest = latest.where(CheckRun.table_key == table_key)
    rows = session.execute(select(CheckRun).where(CheckRun.id.in_(latest))).scalars().all()
    return {(r.table_key, r.check_name): r for r in rows}


def _open_counts(session) -> dict[str, int]:
    rows = session.execute(
        select(Incident.table_key, func.count())
        .where(Incident.status.in_(("open", "acknowledged")))
        .group_by(Incident.table_key)
    ).all()
    return {k: n for k, n in rows}


def _summarize(app_ctx, table: TableConfig, latest, open_counts) -> S.TableSummary:
    checks: list[S.CheckStatus] = []
    entries = [(AVAILABILITY_CHECK, AVAILABILITY_TYPE, "critical", "Can connect and the table exists")]
    entries += [(c.name, c.type, c.severity.value, c.description) for c in table.checks if c.enabled]
    for name, ctype, severity, description in entries:
        run = latest.get((table.key, name))
        checks.append(S.CheckStatus(
            name=name, type=ctype, severity=severity, description=description,
            status=run.status if run else "unknown",
            message=run.message if run else None,
            observed=run.observed if run else None,
            expected=run.expected if run else None,
            last_run_at=run.started_at if run else None,
            duration_ms=run.duration_ms if run else None,
        ))
    run_times = [c.last_run_at for c in checks if c.last_run_at]
    next_runs = app_ctx.scheduler.next_runs() if app_ctx.scheduler else {}
    return S.TableSummary(
        key=table.key, datasource=table.datasource, table=table.table,
        schema_name=table.schema_name, description=table.description, owner=table.owner,
        health=health_of(checks), last_run_at=max(run_times) if run_times else None,
        next_run_at=next_runs.get(table.key), schedule_seconds=table.schedule_seconds or 60,
        open_incidents=open_counts.get(table.key, 0), checks=checks,
    )


def _table_or_404(app_ctx, key: str) -> TableConfig:
    try:
        return app_ctx.config.table(key)
    except KeyError:
        raise HTTPException(404, f"unknown table '{key}'") from None


@router.get("/health")
def api_health():
    return {"status": "ok"}


@router.get("/summary", response_model=S.Summary)
def summary(app_ctx=Depends(ctx)):
    with app_ctx.store.session() as s:
        latest, counts = _latest_runs(s), _open_counts(s)
        tables = [_summarize(app_ctx, t, latest, counts) for t in app_ctx.config.tables]
        by_status = dict(s.execute(
            select(Incident.status, func.count()).group_by(Incident.status)
        ).all())
    health = [t.health for t in tables]
    return S.Summary(
        tables=len(tables), green=health.count("green"), yellow=health.count("yellow"),
        red=health.count("red"), unknown=health.count("unknown"),
        open_incidents=by_status.get("open", 0),
        acknowledged_incidents=by_status.get("acknowledged", 0),
    )


@router.get("/tables", response_model=list[S.TableSummary])
def list_tables(app_ctx=Depends(ctx)):
    with app_ctx.store.session() as s:
        latest, counts = _latest_runs(s), _open_counts(s)
        return [_summarize(app_ctx, t, latest, counts) for t in app_ctx.config.tables]


@router.get("/tables/{key}", response_model=S.TableDetail)
def get_table(key: str, app_ctx=Depends(ctx)):
    table = _table_or_404(app_ctx, key)
    with app_ctx.store.session() as s:
        base = _summarize(app_ctx, table, _latest_runs(s, key), _open_counts(s))
        series = s.execute(
            select(MetricPoint.check_name, MetricPoint.metric)
            .where(MetricPoint.table_key == key)
            .group_by(MetricPoint.check_name, MetricPoint.metric)
            .order_by(MetricPoint.check_name, MetricPoint.metric)
        ).all()
    return S.TableDetail(
        **base.model_dump(), timestamp_column=table.timestamp_column,
        sensitive_columns=table.sensitive_columns,
        metrics=[S.MetricSeriesInfo(check_name=c, metric=m) for c, m in series],
        raw_yaml=table.raw_yaml,
    )


@router.get("/tables/{key}/metrics", response_model=list[S.MetricSeries])
def table_metrics(
    key: str,
    hours: float = Query(6, gt=0, le=24 * 60),
    check: str | None = None,
    metric: str | None = None,
    max_points: int = Query(600, ge=10, le=5000),
    app_ctx=Depends(ctx),
):
    _table_or_404(app_ctx, key)
    since = utcnow() - timedelta(hours=hours)
    stmt = select(MetricPoint).where(MetricPoint.table_key == key,
                                     MetricPoint.observed_at >= since)
    if check:
        stmt = stmt.where(MetricPoint.check_name == check)
    if metric:
        stmt = stmt.where(MetricPoint.metric == metric)
    stmt = stmt.order_by(MetricPoint.check_name, MetricPoint.metric, MetricPoint.observed_at)
    with app_ctx.store.session() as s:
        points = s.execute(stmt).scalars().all()

    grouped: dict[tuple[str, str], list[MetricPoint]] = {}
    for p in points:
        grouped.setdefault((p.check_name, p.metric), []).append(p)
    out = []
    for (check_name, metric_name), pts in grouped.items():
        step = max(1, len(pts) // max_points)
        # Downsample evenly but always keep failing points so incidents stay visible.
        kept = [p for i, p in enumerate(pts) if i % step == 0 or p.status != "pass"]
        out.append(S.MetricSeries(check_name=check_name, metric=metric_name, points=[
            S.MetricPointOut(at=p.observed_at, value=p.value, lower=p.lower, upper=p.upper,
                             status=p.status) for p in kept
        ]))
    return out


@router.get("/tables/{key}/runs", response_model=list[S.CheckRunOut])
def table_runs(key: str, limit: int = Query(50, ge=1, le=500), app_ctx=Depends(ctx)):
    _table_or_404(app_ctx, key)
    with app_ctx.store.session() as s:
        return s.execute(
            select(CheckRun).where(CheckRun.table_key == key)
            .order_by(CheckRun.id.desc()).limit(limit)
        ).scalars().all()


@router.post("/tables/{key}/run", response_model=list[S.RunOutcomeOut])
def run_now(key: str, app_ctx=Depends(ctx)):
    _table_or_404(app_ctx, key)
    return [S.RunOutcomeOut(**o.__dict__) for o in app_ctx.runner.run_table(key)]


@router.post("/tables/{key}/checks/{name}/accept-schema")
def accept_schema(key: str, name: str, app_ctx=Depends(ctx)):
    table = _table_or_404(app_ctx, key)
    try:
        table.check(name)
    except KeyError:
        raise HTTPException(404, f"unknown check '{name}'") from None
    try:
        return app_ctx.runner.accept_schema(key, name)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@router.get("/incidents", response_model=list[S.IncidentOut])
def list_incidents(
    status: str | None = Query(None, description="open, acknowledged, resolved or active"),
    table: str | None = None,
    check: str | None = None,
    limit: int = Query(100, ge=1, le=1000),
    app_ctx=Depends(ctx),
):
    stmt = select(Incident)
    if status == "active":
        stmt = stmt.where(Incident.status.in_(("open", "acknowledged")))
    elif status:
        stmt = stmt.where(Incident.status == status)
    if table:
        stmt = stmt.where(Incident.table_key == table)
    if check:
        stmt = stmt.where(Incident.check_name == check)
    with app_ctx.store.session() as s:
        return s.execute(stmt.order_by(Incident.id.desc()).limit(limit)).scalars().all()


def _incident_detail(app_ctx, incident: Incident) -> S.IncidentDetail:
    out = S.IncidentDetail.model_validate(incident)
    out.dashboard_link = f"{app_ctx.settings.dashboard_url}/incidents/{incident.id}"
    return out


def _load_incident(s, incident_id: int) -> Incident:
    incident = s.execute(
        select(Incident).options(selectinload(Incident.events)).where(Incident.id == incident_id)
    ).scalar_one_or_none()
    if incident is None:
        raise HTTPException(404, f"incident {incident_id} not found")
    return incident


@router.get("/incidents/{incident_id}", response_model=S.IncidentDetail)
def get_incident(incident_id: int, app_ctx=Depends(ctx)):
    with app_ctx.store.session() as s:
        return _incident_detail(app_ctx, _load_incident(s, incident_id))


@router.post("/incidents/{incident_id}/acknowledge", response_model=S.IncidentDetail)
def ack_incident(incident_id: int, body: S.ActionBody | None = None, app_ctx=Depends(ctx)):
    by = (body or S.ActionBody()).by
    with app_ctx.store.session() as s:
        incident = _load_incident(s, incident_id)
        try:
            acknowledge(s, incident, by, utcnow())
        except IncidentStateError as exc:
            raise HTTPException(409, str(exc)) from None
    with app_ctx.store.session() as s:
        return _incident_detail(app_ctx, _load_incident(s, incident_id))


@router.post("/incidents/{incident_id}/resolve", response_model=S.IncidentDetail)
def resolve_incident(incident_id: int, body: S.ActionBody | None = None, app_ctx=Depends(ctx)):
    by = (body or S.ActionBody()).by
    with app_ctx.store.session() as s:
        incident = _load_incident(s, incident_id)
        try:
            alert = resolve(s, incident, by, utcnow())
        except IncidentStateError as exc:
            raise HTTPException(409, str(exc)) from None
    if app_ctx.alert_sender:
        app_ctx.alert_sender.send(alert)
    with app_ctx.store.session() as s:
        return _incident_detail(app_ctx, _load_incident(s, incident_id))


@router.get("/config", response_model=S.ConfigOut)
def get_config(app_ctx=Depends(ctx)):
    cfg = app_ctx.config
    return S.ConfigOut(
        path=str(app_ctx.settings.config_path),
        datasources=[
            S.ConfigDatasource(name=name, url=redact_url(ds.url), description=ds.description)
            for name, ds in cfg.datasources.items()
        ],
        tables=[
            S.ConfigTable(key=t.key, datasource=t.datasource, checks=len(t.checks),
                          raw_yaml=t.raw_yaml)
            for t in cfg.tables
        ],
        check_types=check_types(),
    )
