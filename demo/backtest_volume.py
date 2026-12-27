"""Compare the three volume methods on a simulated seasonal pipeline.

    python -m demo.backtest_volume
    python -m demo.backtest_volume --seeds 7 1 2 3
    python -m demo.backtest_volume --min-relative-spread 0.05

Simulates hourly loads from the same daily + weekly pattern as the demo generator
(demo/seasonality.py), runs the volume check logic from pipeline_doctor.anomaly on
every hour with the same defaults as the live check (VolumeParams), and counts
alerts. The first half of the period is warm-up (history for the baselines);
only the second half is scored, the same hours for every method.

A handful of real failures (loads that drop to 10% of normal) are injected in the
scored period, so a method cannot "win" simply by never alerting.

* false alerts per day: normal hours the method flagged, divided by scored days
* false incidents per day: consecutive flagged hours count once, the way incidents
  group repeat failures
* caught: injected failures the method flagged
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from demo.seasonality import expected_per_minute, poisson
from pipeline_doctor import anomaly
from pipeline_doctor.checks.volume import VolumeParams


@dataclass
class MethodStats:
    method: str
    flagged_normal_hours: int = 0
    incidents_on_normal_data: int = 0
    caught: int = 0
    injected: int = 0
    history: list[tuple[datetime, float]] = field(default_factory=list)
    all_points: list[tuple[datetime, float]] = field(default_factory=list)
    prev_flag: bool = False


def simulate(weeks: int, seed: int, base: float) -> list[tuple[datetime, int]]:
    rng = random.Random(seed)
    start = datetime(2026, 1, 5)  # a Monday
    out = []
    for h in range(weeks * 7 * 24):
        ts = start + timedelta(hours=h)
        lam = sum(expected_per_minute(ts + timedelta(minutes=m), base, seed) for m in range(60))
        out.append((ts, poisson(lam, rng)))
    return out


def evaluate(method: str, value: float, ts: datetime, st: MethodStats, p: VolumeParams,
             fixed_min: float, fixed_max: float) -> bool:
    if method == "fixed":
        return anomaly.fixed_threshold(value, fixed_min, fixed_max).is_anomaly
    z = anomaly.zscore(value, [v for _, v in st.history[-p.history_runs:]],
                       threshold=p.zscore_threshold, min_history=p.min_history,
                       abs_std_floor=1.0, count_data=True)
    if method == "zscore":
        return z.is_anomaly
    since = ts - timedelta(days=p.history_days)
    hist = [(t, v) for t, v in st.all_points if t >= since]
    dow = anomaly.day_of_week_baseline(value, ts, hist, threshold=p.zscore_threshold,
                                       min_weeks=p.min_weeks,
                                       rel_std_floor=p.min_relative_spread)
    return z.is_anomaly if dow.insufficient_history else dow.is_anomaly  # same fallback


def run(weeks: int = 8, seed: int = 7, base: float = 40.0, injected: int = 12,
        params: VolumeParams | None = None) -> dict:
    p = params or VolumeParams(method="day_of_week")
    series = simulate(weeks, seed, base)
    warmup_hours = (weeks // 2) * 7 * 24
    scored_days = (len(series) - warmup_hours) / 24

    # A reasonable fixed threshold someone might pick: half and double the average
    # hourly volume seen during the warm-up period.
    warm_mean = statistics.fmean(v for _, v in series[:warmup_hours])
    fixed_min, fixed_max = round(0.5 * warm_mean), round(2.0 * warm_mean)

    rng = random.Random(seed + 1)
    failure_hours = set(rng.sample(range(warmup_hours, len(series)), injected))

    stats = {m: MethodStats(m) for m in ("fixed", "zscore", "day_of_week")}
    for i, (ts, normal_value) in enumerate(series):
        is_failure = i in failure_hours
        value = round(normal_value * 0.1) if is_failure else normal_value
        for name, st in stats.items():
            flagged = evaluate(name, value, ts, st, p, fixed_min, fixed_max)
            # Same as the live check: the z-score baseline skips points from failing
            # runs, the day-of-week baseline (median/MAD) uses every point.
            st.all_points.append((ts, value))
            if not flagged:
                st.history.append((ts, value))
            if i >= warmup_hours:
                if is_failure:
                    st.injected += 1
                    st.caught += flagged
                elif flagged:
                    st.flagged_normal_hours += 1
                    if not st.prev_flag:
                        st.incidents_on_normal_data += 1
            st.prev_flag = flagged

    return {
        "weeks_simulated": weeks,
        "scored_days": scored_days,
        "seed": seed,
        "base_orders_per_minute": base,
        "fixed_threshold": {"min_rows": fixed_min, "max_rows": fixed_max},
        "params": {"zscore_threshold": p.zscore_threshold, "history_runs": p.history_runs,
                   "min_weeks": p.min_weeks, "min_relative_spread": p.min_relative_spread},
        "methods": {
            name: {
                "false_alerts_per_day": round(st.flagged_normal_hours / scored_days, 2),
                "false_incidents_per_day": round(st.incidents_on_normal_data / scored_days, 2),
                "false_alert_hours_total": st.flagged_normal_hours,
                "caught_injected_failures": f"{st.caught}/{st.injected}",
            }
            for name, st in stats.items()
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--weeks", type=int, default=8)
    parser.add_argument("--seeds", type=int, nargs="+", default=[7])
    parser.add_argument("--base", type=float, default=40.0)
    parser.add_argument("--min-relative-spread", type=float,
                        default=VolumeParams.model_fields["min_relative_spread"].default)
    parser.add_argument("--json", help="also write the results to this file")
    args = parser.parse_args()

    params = VolumeParams(method="day_of_week", min_relative_spread=args.min_relative_spread)
    results = [run(args.weeks, s, args.base, params=params) for s in args.seeds]
    first = results[0]
    print(f"Simulated {first['weeks_simulated']} weeks of hourly loads per seed, scored the "
          f"last {first['scored_days']:.0f} days. Day-of-week min_relative_spread = "
          f"{params.min_relative_spread}.\n")
    print("| Seed | Method | False alerts per day | False incidents per day | "
          "Injected failures caught |")
    print("|---|---|---|---|---|")
    for r in results:
        for name, m in r["methods"].items():
            print(f"| {r['seed']} | {name} | {m['false_alerts_per_day']} | "
                  f"{m['false_incidents_per_day']} | {m['caught_injected_failures']} |")
    for r in results:
        print(f"seed {r['seed']}: fixed threshold {r['fixed_threshold']['min_rows']} to "
              f"{r['fixed_threshold']['max_rows']} rows per hour")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(results, fh, indent=2)


if __name__ == "__main__":
    main()
