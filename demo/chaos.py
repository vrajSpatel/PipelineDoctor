"""Break the demo pipeline on purpose, then fix it.

    python -m demo.chaos stall            # stop loading new data
    python -m demo.chaos stall --undo     # start loading again
    python -m demo.chaos status           # what is currently broken
    python -m demo.chaos reset            # undo everything

Commands and the check that should catch each one:

    stall            freshness     the loader stops; max(updated_at) gets old
    drop-column      schema_drift  orders.coupon_code is dropped
    rename-column    schema_drift  orders.channel is renamed to sales_channel
    null-flood       completeness  60% of new rows have NULL customer_id and amount
    duplicate-burst  uniqueness    a quarter of each batch is written twice
    volume-crash     volume        batches shrink to 5% of normal
    bad-category     distribution  30% of new rows get categories never seen before

Undo also cleans up the bad rows (deletes duplicates, NULL rows, bad categories),
like a backfill fix would, so the incident can resolve on the next check.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import Connection, Engine, delete, inspect, select, text, update

from demo.shop_schema import BAD_CATEGORIES, orders, pipeline_control, shop_engine

DROP_COLUMN = "coupon_code"
RENAME_FROM, RENAME_TO = "channel", "sales_channel"


def _set(conn: Connection, key: str, value: str) -> None:
    updated = conn.execute(
        update(pipeline_control).where(pipeline_control.c.key == key).values(value=value)
    ).rowcount
    if not updated:
        conn.execute(pipeline_control.insert().values(key=key, value=value))


def _get(conn: Connection, key: str, default: str) -> str:
    value = conn.execute(
        select(pipeline_control.c.value).where(pipeline_control.c.key == key)
    ).scalar_one_or_none()
    return default if value is None else value


def _columns(conn: Connection) -> set[str]:
    return {c["name"] for c in inspect(conn).get_columns("orders")}


# ---------------------------------------------------------------- commands

def stall(conn: Connection) -> str:
    _set(conn, "paused", "1")
    return "loader paused"


def stall_undo(conn: Connection) -> str:
    _set(conn, "paused", "0")
    return "loader resumed"


def drop_column(conn: Connection) -> str:
    if DROP_COLUMN not in _columns(conn):
        return f"{DROP_COLUMN} already dropped"
    conn.execute(text(f"ALTER TABLE orders DROP COLUMN {DROP_COLUMN}"))
    return f"dropped orders.{DROP_COLUMN}"


def drop_column_undo(conn: Connection) -> str:
    if DROP_COLUMN in _columns(conn):
        return f"{DROP_COLUMN} already present"
    conn.execute(text(f"ALTER TABLE orders ADD COLUMN {DROP_COLUMN} VARCHAR(20)"))
    return f"re-added orders.{DROP_COLUMN}"


def rename_column(conn: Connection) -> str:
    if RENAME_FROM not in _columns(conn):
        return f"{RENAME_FROM} already renamed"
    conn.execute(text(f"ALTER TABLE orders RENAME COLUMN {RENAME_FROM} TO {RENAME_TO}"))
    return f"renamed orders.{RENAME_FROM} to {RENAME_TO}"


def rename_column_undo(conn: Connection) -> str:
    if RENAME_TO not in _columns(conn):
        return f"{RENAME_FROM} already has its original name"
    conn.execute(text(f"ALTER TABLE orders RENAME COLUMN {RENAME_TO} TO {RENAME_FROM}"))
    return f"renamed orders.{RENAME_TO} back to {RENAME_FROM}"


def null_flood(conn: Connection) -> str:
    _set(conn, "null_flood", "1")
    return "new rows will have NULL customer_id and amount"


def null_flood_undo(conn: Connection) -> str:
    _set(conn, "null_flood", "0")
    n = conn.execute(
        delete(orders).where(orders.c.customer_id.is_(None) | orders.c.amount.is_(None))
    ).rowcount
    return f"null flood stopped, {n} bad rows removed"


def duplicate_burst(conn: Connection) -> str:
    _set(conn, "duplicate_burst", "1")
    return "batches will contain duplicated order_ids"


def duplicate_burst_undo(conn: Connection) -> str:
    _set(conn, "duplicate_burst", "0")
    # Keep the first copy (lowest id) of every order_id and delete the rest.
    n = conn.execute(text(
        "DELETE FROM orders WHERE id NOT IN (SELECT MIN(id) FROM orders GROUP BY order_id)"
    )).rowcount
    return f"duplicate burst stopped, {n} duplicate rows removed"


def volume_crash(conn: Connection) -> str:
    _set(conn, "volume_factor", "0.05")
    return "batches reduced to 5% of normal"


def volume_crash_undo(conn: Connection) -> str:
    _set(conn, "volume_factor", "1.0")
    return "batch size back to normal"


def bad_category(conn: Connection) -> str:
    _set(conn, "bad_category", "1")
    return f"new rows will use categories like {BAD_CATEGORIES[0]!r}"


def bad_category_undo(conn: Connection) -> str:
    _set(conn, "bad_category", "0")
    n = conn.execute(delete(orders).where(orders.c.category.in_(BAD_CATEGORIES))).rowcount
    return f"bad categories stopped, {n} rows removed"


@dataclass(frozen=True)
class Command:
    apply: Callable[[Connection], str]
    undo: Callable[[Connection], str]
    table: str
    check: str


COMMANDS: dict[str, Command] = {
    "stall": Command(stall, stall_undo, "shop.orders", "freshness"),
    "drop-column": Command(drop_column, drop_column_undo, "shop.orders", "schema"),
    "rename-column": Command(rename_column, rename_column_undo, "shop.orders", "schema"),
    "null-flood": Command(null_flood, null_flood_undo, "shop.orders", "completeness"),
    "duplicate-burst": Command(duplicate_burst, duplicate_burst_undo, "shop.orders",
                               "uniqueness"),
    "volume-crash": Command(volume_crash, volume_crash_undo, "shop.orders", "volume"),
    "bad-category": Command(bad_category, bad_category_undo, "shop.orders",
                            "category_values"),
}


def run(command: str, undo: bool = False, engine: Engine | None = None) -> str:
    cmd = COMMANDS[command]
    engine = engine or shop_engine()
    with engine.begin() as conn:
        return (cmd.undo if undo else cmd.apply)(conn)


def status(engine: Engine | None = None) -> dict[str, bool]:
    engine = engine or shop_engine()
    with engine.connect() as conn:
        cols = _columns(conn)
        return {
            "stall": _get(conn, "paused", "0") == "1",
            "drop-column": DROP_COLUMN not in cols,
            "rename-column": RENAME_TO in cols,
            "null-flood": _get(conn, "null_flood", "0") == "1",
            "duplicate-burst": _get(conn, "duplicate_burst", "0") == "1",
            "volume-crash": float(_get(conn, "volume_factor", "1.0")) < 1.0,
            "bad-category": _get(conn, "bad_category", "0") == "1",
        }


def reset(engine: Engine | None = None) -> list[str]:
    engine = engine or shop_engine()
    return [run(name, undo=True, engine=engine) for name in COMMANDS]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=[*COMMANDS, "status", "reset"])
    parser.add_argument("--undo", action="store_true", help="fix what the command broke")
    args = parser.parse_args()

    if args.command == "status":
        for name, active in status().items():
            print(f"{name:<16} {'BROKEN' if active else 'ok'}")
    elif args.command == "reset":
        for line in reset():
            print(line)
    else:
        print(run(args.command, undo=args.undo))


if __name__ == "__main__":
    main()
