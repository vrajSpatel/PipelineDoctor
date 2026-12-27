"""Connections to the databases being monitored, plus small helpers for values read from them."""

from __future__ import annotations

import threading
import uuid
from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import Any

from sqlalchemy import Column, Connection, Engine, MetaData, Table, create_engine, inspect
from sqlalchemy.exc import NoSuchTableError
from sqlalchemy.pool import NullPool


class SourceRegistry:
    """One SQLAlchemy engine per datasource, created on first use."""

    def __init__(self, urls: dict[str, str]):
        self._urls = dict(urls)
        self._engines: dict[str, Engine] = {}
        self._lock = threading.Lock()

    def engine(self, name: str) -> Engine:
        with self._lock:
            if name not in self._engines:
                url = self._urls[name]
                kwargs: dict[str, Any] = {}
                if url.startswith("duckdb"):
                    # DuckDB allows one writer process per file; do not hold the file open
                    # between runs so the pipeline that writes it is never blocked.
                    kwargs["poolclass"] = NullPool
                elif url.startswith("sqlite"):
                    kwargs["connect_args"] = {"timeout": 30}
                else:
                    kwargs["pool_pre_ping"] = True
                self._engines[name] = create_engine(url, **kwargs)
            return self._engines[name]

    def connect(self, name: str) -> Connection:
        return self.engine(name).connect()

    def dispose(self) -> None:
        with self._lock:
            for engine in self._engines.values():
                engine.dispose()
            self._engines.clear()


def reflect_table(conn: Connection, name: str, schema: str | None = None) -> Table:
    """Read the live column list. Raises NoSuchTableError if the table does not exist.

    Only columns are reflected, not keys or indexes: checks need nothing else, it is
    fewer catalog queries per run, and it works on dialects whose catalogs only
    partly imitate PostgreSQL (DuckDB).
    """
    insp = inspect(conn)
    if not insp.has_table(name, schema=schema):
        raise NoSuchTableError(name)
    columns = [Column(c["name"], c["type"]) for c in insp.get_columns(name, schema=schema)]
    return Table(name, MetaData(), *columns, schema=schema)


def to_utc(value: Any) -> datetime | None:
    """Normalise a timestamp read from any database to an aware UTC datetime.

    Naive values are assumed to already be in UTC (the convention for the demo
    pipeline and the usual convention for warehouse tables).
    """
    if value is None:
        return None
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if isinstance(value, date) and not isinstance(value, datetime):
        value = datetime.combine(value, time.min)
    if not isinstance(value, datetime):
        raise TypeError(f"not a timestamp: {value!r}")
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def naive_utc(dt: datetime) -> datetime:
    """Bind parameters are sent as naive UTC so they compare correctly on every dialect."""
    if dt.tzinfo is not None:
        dt = dt.astimezone(UTC)
    return dt.replace(tzinfo=None)


def json_safe(value: Any) -> Any:
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime | date | time):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, bytes | bytearray | memoryview):
        return f"<{len(bytes(value))} bytes>"
    return str(value)


def row_to_dict(row: Any) -> dict[str, Any]:
    return {str(k): json_safe(v) for k, v in row._mapping.items()}
