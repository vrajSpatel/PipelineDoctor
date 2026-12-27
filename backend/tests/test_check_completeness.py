from datetime import timedelta

from pipeline_doctor.checks import Status

from .conftest import NOW, make_events, minutes_ago, run_check


def test_passes_under_threshold(source):
    rows = [{} for _ in range(99)] + [{"customer_id": None}]
    make_events(source, rows)
    result, _ = run_check(source, "completeness", {"columns": ["customer_id"],
                                                   "max_null_rate": 0.05})
    assert result.status == Status.passed
    assert result.metrics[0].name == "null_rate.customer_id"
    assert abs(result.metrics[0].value - 0.01) < 1e-9


def test_fails_over_threshold_with_sample_rows(source):
    rows = [{} for _ in range(10)] + [{"customer_id": None, "amount": None} for _ in range(10)]
    make_events(source, rows)
    result, _ = run_check(source, "completeness", {"columns": ["customer_id", "amount"],
                                                   "max_null_rate": 0.1})
    assert result.status == Status.failed
    assert "customer_id null rate 50.0%" in result.message
    assert len(result.sample_rows) == 5  # capped at the sample limit
    assert all(r["customer_id"] is None for r in result.sample_rows)


def test_per_column_threshold(source):
    rows = [{} for _ in range(8)] + [{"amount": None} for _ in range(2)]
    make_events(source, rows)
    result, _ = run_check(source, "completeness", {"columns": ["amount"], "max_null_rate": 0,
                                                   "thresholds": {"amount": 0.25}})
    assert result.status == Status.passed


def test_recent_window_ignores_old_nulls(source):
    old = [{"updated_at": minutes_ago(120), "customer_id": None} for _ in range(50)]
    new = [{"updated_at": minutes_ago(2)} for _ in range(10)]
    make_events(source, old + new)
    params = {"columns": ["customer_id"], "max_null_rate": 0.0}
    assert run_check(source, "completeness", params)[0].status == Status.failed
    assert run_check(source, "completeness",
                     {**params, "recent_minutes": 10})[0].status == Status.passed


def test_jump_compared_with_history(source):
    rows = [{} for _ in range(85)] + [{"customer_id": None} for _ in range(15)]
    make_events(source, rows)
    history = {"null_rate.customer_id": [(NOW - timedelta(minutes=i), 0.01) for i in range(5)]}
    params = {"columns": ["customer_id"], "max_null_rate": 0.5, "max_increase": 0.05}
    result, _ = run_check(source, "completeness", params, history=history)
    assert result.status == Status.failed
    assert "jumped" in result.message


def test_empty_scope_passes(source):
    make_events(source, [])
    result, _ = run_check(source, "completeness", {"columns": ["customer_id"]})
    assert result.status == Status.passed
