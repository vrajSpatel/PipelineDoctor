"""Daily and weekly order pattern shared by the generator and the volume backtest.

Night hours are quiet, lunch and evening are busy, weekends are busier than
weekdays, and every day gets a small random multiplier so no two Mondays are
identical. All times are UTC.
"""

from __future__ import annotations

import math
import random
from datetime import date, datetime

# Relative order rate for each hour of the day (0 = midnight).
HOURLY = [
    0.30, 0.22, 0.18, 0.16, 0.18, 0.28, 0.50, 0.75, 0.95, 1.05, 1.15, 1.35,
    1.50, 1.35, 1.15, 1.05, 1.05, 1.15, 1.35, 1.55, 1.60, 1.35, 0.95, 0.55,
]
# Monday .. Sunday
WEEKDAY = [0.95, 0.92, 0.95, 1.00, 1.10, 1.30, 1.20]
DAY_NOISE_STD = 0.06


def day_multiplier(day: date, seed: int = 7) -> float:
    rng = random.Random(f"{seed}-{day.isoformat()}")
    return max(0.7, rng.gauss(1.0, DAY_NOISE_STD))


def expected_per_minute(ts: datetime, base: float = 40.0, seed: int = 7) -> float:
    """Expected orders in the minute starting at ``ts``. Hours blend smoothly."""
    h = ts.hour
    frac = ts.minute / 60.0
    hourly = HOURLY[h] * (1 - frac) + HOURLY[(h + 1) % 24] * frac
    return base * hourly * WEEKDAY[ts.weekday()] * day_multiplier(ts.date(), seed)


def poisson(lam: float, rng: random.Random) -> int:
    """Poisson sample without numpy: Knuth for small means, normal approximation above 30."""
    if lam <= 0:
        return 0
    if lam > 30:
        return max(0, round(rng.gauss(lam, math.sqrt(lam))))
    limit, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= limit:
            return k
        k += 1
