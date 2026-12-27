"""Run every chaos command in turn and time how long Pipeline Doctor takes to notice.

    python -m demo.run_demo                          # API on http://localhost:8000
    python -m demo.run_demo --api http://api:8000 --write-metrics

For each failure type:
  1. wait until the matching check has no active incident
  2. apply the chaos command and note the time (t0)
  3. poll the API until an incident for that check is opened -> detection time
  4. undo the command (t1) and poll until the incident resolves -> recovery time

Detection time is measured from the incident's own opened_at timestamp, so the
polling interval of this script does not inflate it. The checks run on their
normal schedule; this script never triggers a run itself.
"""

from __future__ import annotations

import argparse
import json
import platform
import re
import sys
import time
from datetime import UTC, datetime

import httpx

from demo import chaos
from demo.shop_schema import REPO_ROOT, shop_url

RESULTS_DIR = REPO_ROOT / "demo" / "results"
ZSCORE_LEARNING = re.compile(r"learning baseline \(\d+/\d+ runs\)")


def now_utc() -> datetime:
    return datetime.now(UTC)


def parse_ts(value: str) -> datetime:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


class Api:
    def __init__(self, base: str):
        self.client = httpx.Client(base_url=base.rstrip("/"), timeout=10)

    def table(self, key: str) -> dict:
        return self.client.get(f"/api/tables/{key}").raise_for_status().json()

    def active_incidents(self, table: str, check: str) -> list[dict]:
        return self.client.get("/api/incidents", params={
            "status": "active", "table": table, "check": check}).raise_for_status().json()

    def incident(self, incident_id: int) -> dict:
        return self.client.get(f"/api/incidents/{incident_id}").raise_for_status().json()


def wait_for(predicate, timeout: float, interval: float = 1.0, what: str = "condition"):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            value = predicate()
        except httpx.HTTPError:
            value = None
        if value:
            return value
        time.sleep(interval)
    raise TimeoutError(f"timed out after {timeout:.0f}s waiting for {what}")


def warm_up(api: Api, table: str, timeout: float) -> None:
    """Wait until every check of the table has run and the volume baseline is learned."""
    def ready():
        t = api.table(table)
        checks = {c["name"]: c for c in t["checks"]}
        if any(c["status"] == "unknown" for c in checks.values()):
            return False
        vol = checks.get("volume")
        # The z-score part says "learning baseline (3/5 runs)" until it has enough loads.
        # The day-of-week part keeps saying "(0/3 weeks)" for weeks and uses the z-score
        # meanwhile, so it is not something to wait for.
        return not (vol and vol["message"] and ZSCORE_LEARNING.search(vol["message"]))
    print(f"waiting for {table} checks to warm up (volume baseline needs a few loads)...")
    wait_for(ready, timeout, 5, "warm-up")


def run_scenario(api: Api, name: str, detect_timeout: float, resolve_timeout: float) -> dict:
    cmd = chaos.COMMANDS[name]
    print(f"\n== {name}  (expects check '{cmd.check}' on {cmd.table})")

    if api.active_incidents(cmd.table, cmd.check):
        print("   an incident is already active for this check; waiting for it to resolve")
        wait_for(lambda: not api.active_incidents(cmd.table, cmd.check), resolve_timeout, 2,
                 "previous incident to resolve")

    t0 = now_utc()
    print(f"   {t0:%H:%M:%S} apply: {chaos.run(name)}")
    try:
        incident = wait_for(
            lambda: next((i for i in api.active_incidents(cmd.table, cmd.check)
                          if parse_ts(i["opened_at"]) >= t0), None),
            detect_timeout, 1, f"incident on {cmd.check}",
        )
    except TimeoutError as exc:
        print(f"   NOT DETECTED: {exc}")
        print(f"   undo: {chaos.run(name, undo=True)}")
        return {"failure": name, "check": cmd.check, "detected": False}

    detect_s = (parse_ts(incident["opened_at"]) - t0).total_seconds()
    print(f"   incident #{incident['id']} opened after {detect_s:.1f}s: {incident['message']}")

    t1 = now_utc()
    print(f"   {t1:%H:%M:%S} undo: {chaos.run(name, undo=True)}")
    try:
        done = wait_for(lambda: (d := api.incident(incident["id"]))["status"] == "resolved"
                        and d, resolve_timeout, 1, "incident to resolve")
        resolve_s = (parse_ts(done["resolved_at"]) - t1).total_seconds()
        print(f"   resolved after {resolve_s:.1f}s")
    except TimeoutError as exc:
        print(f"   NOT RESOLVED: {exc}")
        resolve_s = None

    return {
        "failure": name, "check": cmd.check, "detected": True, "incident_id": incident["id"],
        "detection_seconds": round(detect_s, 1),
        "resolve_seconds": round(resolve_s, 1) if resolve_s is not None else None,
        "message": incident["message"],
    }


def markdown_table(results: list[dict]) -> str:
    lines = ["| Failure injected | Check that caught it | Detection time (s) "
             "| Time to resolve after undo (s) |",
             "|---|---|---|---|"]
    for r in results:
        det = f"{r['detection_seconds']:.1f}" if r.get("detected") else "not detected"
        res = r.get("resolve_seconds")
        lines.append(f"| {r['failure']} | {r['check']} | {det} | "
                     f"{'-' if res is None else f'{res:.1f}'} |")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--only", nargs="*", choices=list(chaos.COMMANDS),
                        help="run only these failure types")
    parser.add_argument("--detect-timeout", type=float, default=600)
    parser.add_argument("--resolve-timeout", type=float, default=600)
    parser.add_argument("--warmup-timeout", type=float, default=900)
    parser.add_argument("--write-metrics", action="store_true",
                        help="append the results to METRICS.md")
    args = parser.parse_args()

    api = Api(args.api)
    print("resetting any leftover chaos:", "; ".join(chaos.reset()))
    warm_up(api, "shop.orders", args.warmup_timeout)

    started = now_utc()
    names = args.only or list(chaos.COMMANDS)
    results = [run_scenario(api, n, args.detect_timeout, args.resolve_timeout) for n in names]

    table = markdown_table(results)
    print("\n" + table)
    detected = [r for r in results if r.get("detected")]
    if detected:
        worst = max(r["detection_seconds"] for r in detected)
        print(f"\ncaught {len(detected)}/{len(results)} failure types; slowest detection "
              f"{worst:.1f}s")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out = RESULTS_DIR / f"demo_run_{started:%Y%m%dT%H%M%SZ}.json"
    source = shop_url()
    env = {"shop_database": source.split("://")[0], "python": platform.python_version(),
           "platform": platform.platform()}
    out.write_text(json.dumps({"started_at": started.isoformat(), "environment": env,
                               "results": results}, indent=2), encoding="utf-8")
    print(f"results written to {out.relative_to(REPO_ROOT)}")

    if args.write_metrics:
        metrics = REPO_ROOT / "METRICS.md"
        command = " ".join(["python -m demo.run_demo", *sys.argv[1:]])
        block = (f"\n## Chaos demo run {started:%Y-%m-%d %H:%M} UTC "
                 f"(source database: {env['shop_database']})\n\n"
                 f"Command: `{command}`\n\n{table}\n")
        with metrics.open("a", encoding="utf-8") as fh:
            fh.write(block)
        print("appended to METRICS.md")
    return 0 if len(detected) == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
