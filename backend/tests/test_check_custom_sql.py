from pipeline_doctor.checks import Status

from .conftest import make_events, run_check


def test_no_rows_passes(source):
    make_events(source, [{"amount": 5.0}, {"amount": 6.0}])
    result, _ = run_check(source, "custom_sql", {"sql": "SELECT * FROM events WHERE amount < 0"})
    assert result.status == Status.passed
    assert result.metrics[0].value == 0


def test_rows_fail_with_samples_and_total(source):
    make_events(source, [{"amount": -1.0} for _ in range(8)] + [{"amount": 3.0}])
    result, _ = run_check(source, "custom_sql",
                          {"sql": "SELECT order_id, amount FROM events WHERE amount < 0"})
    assert result.status == Status.failed
    assert result.metrics[0].value == 8
    assert len(result.sample_rows) == 5
    assert set(result.sample_rows[0]) == {"order_id", "amount"}


def test_max_rows_allowance(source):
    make_events(source, [{"amount": -1.0}])
    result, _ = run_check(source, "custom_sql",
                          {"sql": "SELECT * FROM events WHERE amount < 0", "max_rows": 1})
    assert result.status == Status.passed
