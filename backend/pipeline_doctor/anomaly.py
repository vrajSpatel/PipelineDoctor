"""Anomaly detection on a metric's history.

Three methods, all pure functions so they are easy to test and reuse in the
offline backtest (demo/backtest_volume.py):

* fixed_threshold: the value must stay between a hand-picked min and max.
* zscore: how many standard deviations the value is from the mean of the last N runs.
* day_of_week_baseline: compares the value with the same weekday and hour in previous
  weeks, so a quiet Sunday night is compared with other Sunday nights and not with
  a busy Monday lunch.
"""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

# For normally distributed data, 1.4826 x MAD estimates the standard deviation.
MAD_TO_STD = 1.4826


@dataclass(frozen=True)
class Evaluation:
    method: str
    is_anomaly: bool
    reason: str
    expected: float | None = None
    lower: float | None = None
    upper: float | None = None
    score: float | None = None
    insufficient_history: bool = False


def fixed_threshold(
    value: float, min_value: float | None = None, max_value: float | None = None
) -> Evaluation:
    if min_value is not None and value < min_value:
        return Evaluation("fixed", True, f"{value:g} is below the minimum {min_value:g}",
                          lower=min_value, upper=max_value)
    if max_value is not None and value > max_value:
        return Evaluation("fixed", True, f"{value:g} is above the maximum {max_value:g}",
                          lower=min_value, upper=max_value)
    return Evaluation("fixed", False, "within fixed bounds", lower=min_value, upper=max_value)


def _std_floor(mean: float, std: float, rel_floor: float, abs_floor: float) -> float:
    return max(std, abs(mean) * rel_floor, abs_floor)


def zscore(
    value: float,
    history: Sequence[float],
    threshold: float = 3.0,
    min_history: int = 5,
    rel_std_floor: float = 0.0,
    abs_std_floor: float = 1e-9,
    count_data: bool = False,
) -> Evaluation:
    """Flag the value if |value - mean| / std is above the threshold.

    The standard deviation has a floor so a perfectly flat history does not turn
    every tiny wobble into an infinite z-score.

    count_data: the values are counts (rows per load). Random arrivals give counts a
    spread of at least sqrt(mean) (Poisson noise), and 14 samples can easily come out
    tighter than that by chance, which makes a normal small batch look like an
    anomaly. With count_data the spread never goes below sqrt(mean).
    """
    values = [float(v) for v in history if v is not None and not math.isnan(v)]
    if len(values) < min_history:
        return Evaluation(
            "zscore", False, f"learning baseline ({len(values)}/{min_history} runs)",
            insufficient_history=True,
        )
    mean = statistics.fmean(values)
    std = statistics.pstdev(values) if len(values) > 1 else 0.0
    if count_data:
        std = max(std, math.sqrt(abs(mean)))
    std = _std_floor(mean, std, rel_std_floor, abs_std_floor)
    z = (value - mean) / std
    lower, upper = mean - threshold * std, mean + threshold * std
    if abs(z) > threshold:
        side = "above" if z > 0 else "below"
        reason = f"{value:g} is {abs(z):.1f} std devs {side} the mean of the last {len(values)} runs"
        return Evaluation("zscore", True, reason, mean, lower, upper, z)
    return Evaluation("zscore", False, f"z-score {z:.2f}", mean, lower, upper, z)


def day_of_week_baseline(
    value: float,
    at: datetime,
    history: Sequence[tuple[datetime, float]],
    threshold: float = 3.0,
    min_weeks: int = 3,
    rel_std_floor: float = 0.10,
    abs_std_floor: float = 1.0,
    timezone: str = "UTC",
) -> Evaluation:
    """Compare with the same weekday and hour on earlier dates.

    Several runs can fall in the same hour on one day; they are reduced to their
    median so each past week counts once. The baseline uses the median and the MAD
    (median absolute deviation) of those weekly values instead of mean and standard
    deviation. With only 3 to 5 weeks of samples, one bad week (an outage last
    Monday) would drag a mean down and blow up a standard deviation; the median and
    MAD barely move. That is also why this method can be fed the full history,
    failed runs included, without learning outages as normal.
    """
    tz = ZoneInfo(timezone)
    local_at = _as_aware(at).astimezone(tz)
    per_day: dict[object, list[float]] = defaultdict(list)
    for ts, v in history:
        local = _as_aware(ts).astimezone(tz)
        if (
            local.weekday() == local_at.weekday()
            and local.hour == local_at.hour
            and local.date() < local_at.date()
        ):
            per_day[local.date()].append(float(v))

    weekly = [statistics.median(vals) for _, vals in sorted(per_day.items())]
    if len(weekly) < min_weeks:
        return Evaluation(
            "day_of_week", False,
            f"learning baseline ({len(weekly)}/{min_weeks} weeks for "
            f"{local_at:%a} {local_at:%H}:00)",
            insufficient_history=True,
        )
    center = statistics.median(weekly)
    mad = statistics.median(abs(v - center) for v in weekly)
    spread = _std_floor(center, MAD_TO_STD * mad, rel_std_floor, abs_std_floor)
    z = (value - center) / spread
    lower, upper = center - threshold * spread, center + threshold * spread
    label = f"{local_at:%a} {local_at:%H}:00"
    if abs(z) > threshold:
        side = "above" if z > 0 else "below"
        reason = (f"{value:g} is {abs(z):.1f} robust std devs {side} the usual {center:.0f} "
                  f"for {label} ({len(weekly)} weeks)")
        return Evaluation("day_of_week", True, reason, center, lower, upper, z)
    return Evaluation("day_of_week", False, f"robust z-score {z:.2f} vs {label} baseline",
                      center, lower, upper, z)


def _as_aware(ts: datetime) -> datetime:
    return ts if ts.tzinfo is not None else ts.replace(tzinfo=UTC)
