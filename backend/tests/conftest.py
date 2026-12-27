"""Shared fixtures.

The metadata store runs on a throwaway PostgreSQL container (testcontainers) when
Docker is available, and on a SQLite file otherwise. Set PD_TEST_DB=postgres to
require PostgreSQL (CI does this) or PD_TEST_DB=sqlite to skip Docker entirely.

Checks are tested against SQLite and DuckDB, plus PostgreSQL when the container
is up, to prove the same check code works on each dialect.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import (
    Column,
    DateTime,
    Engine,
    Float,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
)
from sqlalchemy.pool import NullPool

from pipeline_doctor.checks import get_check_class
from pipeline_doctor.checks.base import CheckContext, CheckResult, HistoryPoint
from pipeline_doctor.config import CheckConfig, TableConfig
from pipeline_doctor.db import MetadataStore
from pipeline_doctor.sources import reflect_table

NOW = datetime(2026, 1, 7, 12, 0, 0, tzinfo=UTC)  # a Wednesday, noon UTC

_PG: dict[str, Any] = {}


def _postgres_url() -> str | None:
    mode = os.environ.get("PD_TEST_DB", "auto").lower()
    if mode == "sqlite":
        return None
    if "url" in _PG:
        return _PG["url"]
    try:
        from testcontainers.postgres import PostgresContainer

        container = PostgresContainer("postgres:16-alpine", driver="psycopg")
        container.start()
    except Exception as exc:  # Docker not installed or not running
        if mode == "postgres":
            raise RuntimeError(f"PD_TEST_DB=postgres but PostgreSQL could not start: {exc}") from exc
        _PG["url"] = None
        return None
    _PG["container"] = container
    _PG["url"] = container.get_connection_url()
    return _PG["url"]


def pytest_sessionfinish(session, exitstatus):
    container = _PG.get("container")
    if container is not None:
        container.stop()


def pytest_report_header(config):
    mode = os.environ.get("PD_TEST_DB", "auto")
    return f"PD_TEST_DB={mode} (metadata store: PostgreSQL if Docker is available, else SQLite)"


@pytest.fixture
def store(tmp_path) -> Iterator[MetadataStore]:
    url = _postgres_url()
    s = MetadataStore(url) if url else MetadataStore(f"sqlite:///{tmp_path / 'meta.db'}")
    s.drop_all()
    s.create_all()
    yield s
    s.drop_all()
    s.dispose()


def _source_params() -> list[str]:
    params = ["sqlite", "duckdb"]
    if os.environ.get("PD_TEST_DB", "auto").lower() == "postgres":
        params.append("postgres")
    return params


@pytest.fixture(params=_source_params())
def source(request, tmp_path) -> Iterator[Engine]:
    """An empty database of each supported kind for check tests."""
    if request.param == "sqlite":
        engine = create_engine(f"sqlite:///{tmp_path / 'src.db'}")
    elif request.param == "duckdb":
        engine = create_engine(f"duckdb:///{tmp_path / 'src.duckdb'}", poolclass=NullPool)
    else:
        url = _postgres_url()
        if not url:
            pytest.skip("PostgreSQL not available")
        engine = create_engine(url)
        with engine.begin() as conn:
            conn.exec_driver_sql("DROP TABLE IF EXISTS events")
    yield engine
    engine.dispose()


def events_table(md: MetaData | None = None) -> Table:
    return Table(
        "events", md or MetaData(),
        Column("id", Integer),
        Column("order_id", String(20)),
        Column("customer_id", String(20)),
        Column("email", String(50)),
        Column("category", String(20)),
        Column("amount", Float),
        Column("updated_at", DateTime),
        Column("loaded_at", DateTime),
    )


def make_events(engine: Engine, rows: list[dict]) -> Table:
    """Create the events table and insert rows. Missing keys get sensible defaults."""
    table = events_table()
    table.metadata.drop_all(engine)
    table.metadata.create_all(engine)
    base = NOW.replace(tzinfo=None)
    full = []
    for i, r in enumerate(rows):
        full.append({
            "id": i + 1, "order_id": f"O{i + 1}", "customer_id": f"C{i % 7}",
            "email": f"user{i}@example.com", "category": "books", "amount": 10.0 + i % 5,
            "updated_at": base - timedelta(minutes=1), "loaded_at": base, **r,
        })
    if full:
        with engine.begin() as conn:
            conn.execute(table.insert(), full)
    return table


def run_check(
    engine: Engine,
    check_type: str,
    params: dict,
    *,
    now: datetime = NOW,
    history: dict[str, list[tuple[datetime, float]]] | None = None,
    state: dict | None = None,
    table: str = "events",
    timestamp_column: str | None = "updated_at",
) -> tuple[CheckResult, dict]:
    """Run one check against a table with an in-memory history, no metadata store."""
    cls = get_check_class(check_type)
    check = cls(cls.Params(**params))
    hist = history or {}

    def history_fn(metric, limit=None, since=None, include_failed=False):
        pts = [HistoryPoint(at, v) for at, v in hist.get(metric, [])]
        if since is not None:
            pts = [p for p in pts if p.at >= since]
        return pts[-limit:] if limit else pts

    state = {} if state is None else state
    tcfg = TableConfig(datasource="src", table=table, key=f"src.{table}",
                       timestamp_column=timestamp_column, schedule_seconds=60)
    ccfg = CheckConfig(type=check_type, name=check_type, params=check.params)
    with engine.connect() as conn:
        ctx = CheckContext(conn=conn, table=reflect_table(conn, table), table_config=tcfg,
                           check_config=ccfg, now=now, history_fn=history_fn, state=state,
                           sample_limit=5)
        return check.run(ctx), state


def minutes_ago(n: float) -> datetime:
    return NOW.replace(tzinfo=None) - timedelta(minutes=n)
