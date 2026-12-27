"""Command line entry point.

    python -m pipeline_doctor serve            # API + scheduler (+ dashboard if built)
    python -m pipeline_doctor run-once         # run every check once and print results
    python -m pipeline_doctor validate-config  # parse the YAML and report problems
    python -m pipeline_doctor list-tables      # tables and checks being monitored
"""

from __future__ import annotations

import argparse
import logging
import sys

from pipeline_doctor.config import ConfigError, load_config
from pipeline_doctor.settings import get_settings


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    uvicorn.run("pipeline_doctor.api.app:create_app", factory=True, host=args.host,
                port=args.port, log_level="info")
    return 0


def _validate(args: argparse.Namespace) -> int:
    settings = get_settings()
    path = args.config or settings.config_path
    try:
        cfg = load_config(path)
    except ConfigError as exc:
        print(f"invalid config ({path}): {exc}", file=sys.stderr)
        return 1
    checks = sum(len(t.checks) for t in cfg.tables)
    print(f"config OK: {len(cfg.datasources)} datasource(s), {len(cfg.tables)} table(s), "
          f"{checks} check(s)")
    return 0


def _list_tables(args: argparse.Namespace) -> int:
    settings = get_settings()
    cfg = load_config(args.config or settings.config_path)
    for t in cfg.tables:
        print(f"{t.key}  (every {t.schedule_seconds}s)")
        for c in t.checks:
            print(f"    - {c.name:<24} {c.type:<14} {c.severity.value}")
    print(f"{len(cfg.tables)} table(s), {sum(len(t.checks) for t in cfg.tables)} check(s)")
    return 0


def _run_once(args: argparse.Namespace) -> int:
    from pipeline_doctor.api.app import build_context

    app_ctx = build_context()
    app_ctx.store.create_all()
    keys = [args.table] if args.table else [t.key for t in app_ctx.config.tables]
    failing = 0
    for key in keys:
        print(key)
        for o in app_ctx.runner.run_table(key):
            mark = {"pass": "ok  ", "fail": "FAIL", "error": "ERR "}.get(o.status, o.status)
            print(f"  [{mark}] {o.check_name:<24} {o.message}  ({o.duration_ms:.0f} ms)")
            failing += o.status in ("fail", "error")
    app_ctx.sources.dispose()
    return 1 if failing and args.strict else 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(prog="pipeline-doctor")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("serve", help="start the API, the scheduler and the dashboard")
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(func=_serve)

    p = sub.add_parser("run-once", help="run checks once and print the results")
    p.add_argument("--table", help="table key, e.g. shop.orders")
    p.add_argument("--strict", action="store_true", help="exit 1 if any check fails")
    p.set_defaults(func=_run_once)

    p = sub.add_parser("validate-config", help="validate the YAML config")
    p.add_argument("--config")
    p.set_defaults(func=_validate)

    p = sub.add_parser("list-tables", help="list monitored tables and their checks")
    p.add_argument("--config")
    p.set_defaults(func=_list_tables)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
