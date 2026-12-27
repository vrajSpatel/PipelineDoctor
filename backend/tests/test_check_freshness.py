import pytest

from pipeline_doctor.checks import ColumnMissing, Status

from .conftest import make_events, minutes_ago, run_check


def test_fresh_table_passes(source):
    make_events(source, [{"updated_at": minutes_ago(1)}, {"updated_at": minutes_ago(30)}])
    result, _ = run_check(source, "freshness", {"max_age_minutes": 5})
    assert result.status == Status.passed
    assert result.metrics[0].name == "age_minutes"
    assert result.metrics[0].value == pytest.approx(1.0, abs=0.01)


def test_stale_table_fails(source):
    make_events(source, [{"updated_at": minutes_ago(12)}])
    result, _ = run_check(source, "freshness", {"max_age_minutes": 5})
    assert result.status == Status.failed
    assert "stale" in result.message
    assert result.metrics[0].upper == 5


def test_empty_table_fails(source):
    make_events(source, [])
    result, _ = run_check(source, "freshness", {"max_age_minutes": 5})
    assert result.status == Status.failed
    assert result.observed == "no rows"


def test_explicit_column_overrides_table_timestamp(source):
    make_events(source, [{"updated_at": minutes_ago(60), "loaded_at": minutes_ago(1)}])
    result, _ = run_check(source, "freshness", {"max_age_minutes": 5, "column": "loaded_at"})
    assert result.status == Status.passed


def test_missing_column_raises(source):
    make_events(source, [{}])
    with pytest.raises(ColumnMissing, match="nope"):
        run_check(source, "freshness", {"max_age_minutes": 5, "column": "nope"})
