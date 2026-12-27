from datetime import UTC, datetime, timedelta

from pipeline_doctor import anomaly

MON_NOON = datetime(2026, 2, 2, 12, 0, tzinfo=UTC)  # a Monday


def test_fixed_threshold():
    assert anomaly.fixed_threshold(5, min_value=10).is_anomaly
    assert anomaly.fixed_threshold(50, max_value=40).is_anomaly
    assert not anomaly.fixed_threshold(20, 10, 40).is_anomaly


def test_zscore_needs_history_first():
    ev = anomaly.zscore(100, [10, 11, 12], min_history=5)
    assert not ev.is_anomaly and ev.insufficient_history
    assert "3/5" in ev.reason


def test_zscore_flags_outlier_both_directions():
    history = [100, 102, 98, 101, 99, 100, 103, 97]
    assert anomaly.zscore(60, history).is_anomaly
    assert anomaly.zscore(140, history).is_anomaly
    ok = anomaly.zscore(101, history)
    assert not ok.is_anomaly
    assert ok.lower < 101 < ok.upper


def test_zscore_flat_history_uses_floor():
    # A perfectly flat history has std 0; the floor stops tiny changes being infinite z.
    ev = anomaly.zscore(101, [100] * 10, abs_std_floor=1.0)
    assert not ev.is_anomaly
    assert anomaly.zscore(110, [100] * 10, abs_std_floor=1.0).is_anomaly


def test_zscore_count_data_spread_is_at_least_poisson_noise():
    # 13 batch sizes that happen to be tight (std about 3) around a mean of about 31.
    history = [35, 28, 28, 29, 35, 35, 28, 37, 29, 30, 34, 33, 30]
    assert anomaly.zscore(21, history).is_anomaly  # plain z-score: a false alert
    ev = anomaly.zscore(21, history, count_data=True)  # spread floored at sqrt(31) = 5.6
    assert not ev.is_anomaly
    assert anomaly.zscore(2, history, count_data=True).is_anomaly  # a real crash


def weekly_history(weeks: int, value_for_week) -> list[tuple[datetime, float]]:
    pts = []
    for w in range(1, weeks + 1):
        day = MON_NOON - timedelta(weeks=w)
        for minute in (0, 20, 40):
            pts.append((day + timedelta(minutes=minute), value_for_week(w)))
        # A busy Tuesday noon that must not leak into Monday's baseline.
        pts.append((day + timedelta(days=1), 10_000))
        # A quiet Monday night that must not leak into Monday noon.
        pts.append((day + timedelta(hours=10), 5))
    return pts


def test_day_of_week_learning_until_min_weeks():
    ev = anomaly.day_of_week_baseline(100, MON_NOON, weekly_history(2, lambda w: 100))
    assert ev.insufficient_history and "2/3" in ev.reason


def test_day_of_week_compares_same_weekday_and_hour_only():
    hist = weekly_history(4, lambda w: 1000 + w * 10)
    normal = anomaly.day_of_week_baseline(1020, MON_NOON, hist)
    assert not normal.is_anomaly
    assert 1010 <= normal.expected <= 1040
    assert anomaly.day_of_week_baseline(300, MON_NOON, hist).is_anomaly


def test_day_of_week_is_robust_to_one_bad_week():
    # Week 1 had an outage (value 50). Mean/std would widen the band so much that a
    # real drop to 500 passes; median/MAD keeps the baseline near 1000.
    hist = weekly_history(4, lambda w: 50 if w == 1 else 1000 + w)
    ev = anomaly.day_of_week_baseline(500, MON_NOON, hist)
    assert ev.is_anomaly
    assert ev.expected > 900


def test_day_of_week_timezone_buckets_by_local_hour():
    # 12:00 UTC is 08:00 in Halifax (UTC-4 in winter); the bucket follows local time.
    ev = anomaly.day_of_week_baseline(100, MON_NOON, [], timezone="America/Halifax")
    assert "Mon 08:00" in ev.reason
