"""Tables of the demo shop database."""

from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy import (
    Column,
    Date,
    DateTime,
    Engine,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    create_engine,
    event,
)

REPO_ROOT = Path(__file__).resolve().parents[1]

metadata = MetaData()

customers = Table(
    "customers", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("customer_id", String(20), nullable=False, index=True),
    Column("email", String(120)),
    Column("country", String(2)),
    Column("signup_at", DateTime),
    Column("updated_at", DateTime, index=True),
)

# A raw landing table, like the ones loaded by ingestion tools: no unique constraint
# on order_id, so a retried load can write the same order twice.
orders = Table(
    "orders", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("order_id", String(32), nullable=False, index=True),
    Column("customer_id", String(20)),
    Column("customer_email", String(120)),
    Column("category", String(30)),
    Column("amount", Numeric(10, 2)),
    Column("currency", String(3)),
    Column("status", String(20)),
    Column("channel", String(20)),
    Column("coupon_code", String(20)),
    Column("created_at", DateTime),
    Column("updated_at", DateTime, index=True),
    Column("loaded_at", DateTime, index=True),
)

daily_sales = Table(
    "daily_sales", metadata,
    Column("sales_date", Date, primary_key=True),
    Column("category", String(30), primary_key=True),
    Column("order_count", Integer),
    Column("revenue", Numeric(12, 2)),
    Column("refreshed_at", DateTime),
)

# The generator reads this table on every tick; chaos.py writes to it.
pipeline_control = Table(
    "pipeline_control", metadata,
    Column("key", String(50), primary_key=True),
    Column("value", String(200)),
)

CATEGORIES = {
    "electronics": (0.18, 180.0),
    "books": (0.16, 22.0),
    "home": (0.16, 65.0),
    "clothing": (0.20, 48.0),
    "beauty": (0.12, 30.0),
    "sports": (0.10, 75.0),
    "toys": (0.08, 35.0),
}
BAD_CATEGORIES = ["UNKNOWN", "test_category", "electronics "]
STATUSES = ["placed", "paid", "shipped"]
CHANNELS = ["web", "mobile", "marketplace"]
COUNTRIES = ["CA", "US", "GB", "IN", "DE", "FR"]


def shop_url() -> str:
    return os.environ.get("SHOP_DATABASE_URL", f"sqlite:///{REPO_ROOT / 'shop.db'}")


def shop_engine(url: str | None = None) -> Engine:
    url = url or shop_url()
    if not url.startswith("sqlite"):
        return create_engine(url, pool_pre_ping=True)
    engine = create_engine(url, connect_args={"timeout": 30})

    @event.listens_for(engine, "connect")
    def _wal(dbapi_conn, _record):
        # WAL lets Pipeline Doctor read while the generator writes (local runs without Docker).
        dbapi_conn.execute("PRAGMA journal_mode=WAL")

    return engine
