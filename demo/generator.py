"""Demo pipeline: writes a batch of fake e-commerce orders every minute.

    python -m demo.generator                 # run forever (Ctrl+C to stop)
    python -m demo.generator --once          # write one batch and exit

Environment:
    SHOP_DATABASE_URL           where to write (default: sqlite file shop.db in the repo)
    GENERATOR_INTERVAL_SECONDS  seconds between batches (default 60)
    BASE_ORDERS_PER_MINUTE      average order rate before the daily/weekly pattern (default 40)
    SEED_HOURS                  hours of history to backfill into an empty database (default 3)

chaos.py changes the generator's behaviour through the pipeline_control table, so
nothing has to be restarted to break or fix the pipeline.
"""

from __future__ import annotations

import argparse
import logging
import math
import os
import random
import signal
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import Engine, delete, func, inspect, select

from demo import seasonality
from demo.shop_schema import (
    BAD_CATEGORIES,
    CATEGORIES,
    CHANNELS,
    COUNTRIES,
    STATUSES,
    customers,
    daily_sales,
    metadata,
    orders,
    pipeline_control,
    shop_engine,
)

log = logging.getLogger("generator")

DEFAULT_CONTROL = {
    "paused": "0",
    "volume_factor": "1.0",
    "null_flood": "0",
    "duplicate_burst": "0",
    "bad_category": "0",
}


def utcnow_naive() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None, microsecond=0)


@dataclass
class TickResult:
    at: datetime
    orders: int
    customers: int
    skipped: bool = False


class OrderGenerator:
    def __init__(self, engine: Engine, base_per_minute: float = 40.0, seed: int | None = None):
        self.engine = engine
        self.base = base_per_minute
        self.rng = random.Random(seed)
        names = list(CATEGORIES)
        self._cat_names = names
        self._cat_weights = [CATEGORIES[n][0] for n in names]

    # ----------------------------------------------------------------- setup
    def ensure_schema(self) -> None:
        metadata.create_all(self.engine)
        with self.engine.begin() as conn:
            existing = {r[0] for r in conn.execute(select(pipeline_control.c.key))}
            for k, v in DEFAULT_CONTROL.items():
                if k not in existing:
                    conn.execute(pipeline_control.insert().values(key=k, value=v))

    def seed(self, hours: float, now: datetime | None = None) -> int:
        """Backfill history into an empty database so checks have something to look at."""
        now = now or utcnow_naive()
        with self.engine.connect() as conn:
            if conn.execute(select(func.count()).select_from(orders)).scalar_one():
                return 0
        self._seed_customers(2000, now)
        start = now.replace(second=0) - timedelta(minutes=int(hours * 60))
        total = 0
        ts = start
        while ts < now.replace(second=0):
            total += self._write_batch(ts, DEFAULT_CONTROL)
            self._write_customers(ts)
            ts += timedelta(minutes=1)
        self._refresh_daily_sales(now)
        log.info("seeded %d orders over the last %.1f hours", total, hours)
        return total

    def _seed_customers(self, n: int, now: datetime) -> None:
        rows = []
        for i in range(1, n + 1):
            signup = now - timedelta(minutes=self.rng.randint(60, 90 * 24 * 60))
            rows.append(self._customer_row(i, signup))
        with self.engine.begin() as conn:
            conn.execute(customers.insert(), rows)

    def _customer_row(self, n: int, at: datetime) -> dict:
        return {
            "customer_id": f"C{n:06d}", "email": f"customer{n}@example.com",
            "country": self.rng.choice(COUNTRIES), "signup_at": at, "updated_at": at,
        }

    # ----------------------------------------------------------------- control
    def control(self) -> dict[str, str]:
        with self.engine.connect() as conn:
            rows = conn.execute(select(pipeline_control.c.key, pipeline_control.c.value)).all()
        return {**DEFAULT_CONTROL, **{k: v for k, v in rows}}

    # ----------------------------------------------------------------- tick
    def tick(self, now: datetime | None = None) -> TickResult:
        now = now or utcnow_naive()
        ctl = self.control()
        if ctl["paused"] == "1":
            log.info("paused by chaos (stall): no data written")
            return TickResult(now, 0, 0, skipped=True)
        n_orders = self._write_batch(now, ctl)
        n_customers = self._write_customers(now)
        self._refresh_daily_sales(now)
        return TickResult(now, n_orders, n_customers)

    def _order_row(self, now: datetime, i: int, max_customer: int) -> dict:
        cat = self.rng.choices(self._cat_names, self._cat_weights)[0]
        mean = CATEGORIES[cat][1]
        amount = round(mean * math.exp(self.rng.gauss(0, 0.5) - 0.125), 2)
        cust = self.rng.randint(1, max(max_customer, 1))
        created = now - timedelta(seconds=self.rng.randint(0, 55))
        return {
            "order_id": f"ORD-{now:%Y%m%d%H%M%S}-{i:04d}",
            "customer_id": f"C{cust:06d}",
            "customer_email": f"customer{cust}@example.com",
            "category": cat,
            "amount": amount,
            "currency": "CAD",
            "status": self.rng.choices(STATUSES, [0.5, 0.4, 0.1])[0],
            "channel": self.rng.choices(CHANNELS, [0.55, 0.35, 0.10])[0],
            "coupon_code": self.rng.choice(["SAVE10", "WELCOME5", "FREESHIP"])
            if self.rng.random() < 0.12 else None,
            "created_at": created,
            "updated_at": created,
            "loaded_at": now,
        }

    def _write_batch(self, now: datetime, ctl: dict[str, str]) -> int:
        expected = seasonality.expected_per_minute(now, self.base)
        n = seasonality.poisson(expected * float(ctl["volume_factor"]), self.rng)
        with self.engine.begin() as conn:
            max_customer = conn.execute(select(func.count()).select_from(customers)).scalar_one()
            live_columns = {c["name"] for c in inspect(conn).get_columns("orders")}
            rows = [self._order_row(now, i, max_customer) for i in range(n)]

            if ctl["null_flood"] == "1":
                for r in rows:
                    if self.rng.random() < 0.6:
                        r["customer_id"] = None
                        r["amount"] = None
            if ctl["bad_category"] == "1":
                for r in rows:
                    if self.rng.random() < 0.3:
                        r["category"] = self.rng.choice(BAD_CATEGORIES)
            if ctl["duplicate_burst"] == "1" and rows:
                # An at-least-once retry: part of the batch is written a second time.
                rows += [dict(r) for r in self.rng.sample(rows, max(1, len(rows) // 4))]

            # After a schema change (drop-column / rename-column) the pipeline keeps
            # writing the columns it knows that still exist, like a real loader would.
            rows = [{k: v for k, v in r.items() if k in live_columns} for r in rows]
            if rows:
                conn.execute(orders.insert(), rows)
        return len(rows)

    def _write_customers(self, now: datetime) -> int:
        lam = seasonality.expected_per_minute(now, 1.0)  # about 1 sign-up a minute at peak
        n = seasonality.poisson(lam, self.rng)
        if not n:
            return 0
        with self.engine.begin() as conn:
            start = conn.execute(select(func.count()).select_from(customers)).scalar_one() + 1
            conn.execute(customers.insert(), [self._customer_row(start + i, now)
                                              for i in range(n)])
        return n

    def _refresh_daily_sales(self, now: datetime) -> None:
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        with self.engine.begin() as conn:
            agg = conn.execute(
                select(orders.c.category, func.count(), func.sum(orders.c.amount))
                .where(orders.c.created_at >= day_start, orders.c.category.is_not(None))
                .group_by(orders.c.category)
            ).all()
            conn.execute(delete(daily_sales).where(daily_sales.c.sales_date == day_start.date()))
            if agg:
                conn.execute(daily_sales.insert(), [
                    {"sales_date": day_start.date(), "category": cat, "order_count": cnt,
                     "revenue": round(float(rev or 0), 2), "refreshed_at": now}
                    for cat, cnt, rev in agg
                ])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--once", action="store_true", help="write one batch and exit")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s generator: %(message)s")

    interval = int(os.environ.get("GENERATOR_INTERVAL_SECONDS", "60"))
    base = float(os.environ.get("BASE_ORDERS_PER_MINUTE", "40"))
    seed_hours = float(os.environ.get("SEED_HOURS", "3"))

    engine = shop_engine()
    gen = OrderGenerator(engine, base)
    for _ in range(30):  # the database container may still be starting
        try:
            gen.ensure_schema()
            break
        except Exception as exc:
            log.info("waiting for database (%s)", type(exc).__name__)
            time.sleep(2)
    else:
        raise SystemExit("database not reachable")
    gen.seed(seed_hours)
    ready_file = os.environ.get("GENERATOR_READY_FILE")
    if ready_file:  # lets docker compose start the API only once the tables exist
        with open(ready_file, "w", encoding="utf-8") as fh:
            fh.write("ready\n")

    stop = {"flag": False}
    signal.signal(signal.SIGTERM, lambda *_: stop.update(flag=True))
    while not stop["flag"]:
        try:
            r = gen.tick()
            if not r.skipped:
                log.info("wrote %d orders, %d customers", r.orders, r.customers)
        except Exception as exc:  # keep running through chaos-induced errors
            log.warning("batch failed: %s", exc)
        if args.once:
            break
        time.sleep(interval - (time.time() % interval))


if __name__ == "__main__":
    main()
