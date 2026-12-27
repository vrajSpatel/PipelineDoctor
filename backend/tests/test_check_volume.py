from datetime import timedelta

import pytest
from pydantic import ValidationError

from pipeline_doctor.checks import Status
from pipeline_doctor.checks.volume import VolumeParams

from .conftest import NOW, make_events, minutes_ago, run_check


def batch_rows(n_latest: int, n_previous: int = 30) -> list[dict]:
    rows = [{"loaded_at": minutes_ago(1)} for _ in range(n_previous)]
    rows += [{"loaded_at": minutes_ago(0)} for _ in range(n_latest)]
    return rows


def steady_history(value: float = 40, n: int = 14):
    return {"row_count": [(NOW - timedelta(minutes=i + 1), value + (i % 3) - 1)
                          for i in reversed(range(n))]}


def test_fixed_threshold(source):
    make_events(source, [{} for _ in range(5)])
    result, _ = run_check(source, "volume", {"method": "fixed", "min_rows": 10})
    assert result.status == Status.failed
    assert "below the minimum" in result.message


def test_counts_only_the_latest_batch(source):
    make_events(source, batch_rows(n_latest=7, n_previous=30))
    result, _ = run_check(source, "volume", {"method": "fixed", "min_rows": 1,
                                             "batch_column": "loaded_at"})
    assert result.metrics[0].value == 7
    assert result.details["scope"] == "latest load"


def test_window_counts_recent_rows(source):
    rows = [{"updated_at": minutes_ago(m)} for m in (1, 2, 3, 20, 30)]
    make_events(source, rows)
    result, _ = run_check(source, "volume", {"method": "fixed", "min_rows": 1,
                                             "window_minutes": 5})
    assert result.metrics[0].value == 3


def test_zscore_learns_before_judging(source):
    make_events(source, batch_rows(n_latest=2))
    result, _ = run_check(source, "volume", {"batch_column": "loaded_at"},
                          history={"row_count": [(NOW, 40)] * 3})
    assert result.status == Status.passed
    assert "learning" in result.message


def test_zscore_catches_volume_crash(source):
    make_events(source, batch_rows(n_latest=2))
    result, _ = run_check(source, "volume", {"batch_column": "loaded_at"},
                          history=steady_history())
    assert result.status == Status.failed
    assert result.metrics[0].lower is not None and result.metrics[0].upper is not None


def test_zscore_normal_batch_passes(source):
    make_events(source, batch_rows(n_latest=40))
    result, _ = run_check(source, "volume", {"batch_column": "loaded_at"},
                          history=steady_history())
    assert result.status == Status.passed


def test_same_batch_is_not_counted_twice(source):
    make_events(source, batch_rows(n_latest=40))
    params = {"batch_column": "loaded_at"}
    first, state = run_check(source, "volume", params, history=steady_history())
    assert first.metrics
    second, _ = run_check(source, "volume", params, history=steady_history(), state=state)
    assert second.status == first.status
    assert second.metrics == []  # no new history point for a load already seen
    assert second.details["repeat"] is True


def test_day_of_week_falls_back_to_zscore(source):
    make_events(source, batch_rows(n_latest=2))
    result, _ = run_check(source, "volume", {"batch_column": "loaded_at",
                                             "method": "day_of_week"},
                          history=steady_history())
    assert result.status == Status.failed
    assert result.details["method"] == "zscore (fallback)"
    assert "day-of-week: learning" in result.details["reason"]


def test_day_of_week_uses_weekly_baseline(source):
    make_events(source, batch_rows(n_latest=40))
    history = {"row_count": [(NOW - timedelta(weeks=w), 41.0) for w in (4, 3, 2, 1)]}
    result, _ = run_check(source, "volume", {"batch_column": "loaded_at",
                                             "method": "day_of_week"}, history=history)
    assert result.status == Status.passed
    assert result.details["method"] == "day_of_week"


def test_params_validation():
    with pytest.raises(ValidationError):
        VolumeParams(method="fixed")
    with pytest.raises(ValidationError):
        VolumeParams(batch_column="a", window_minutes=5)
