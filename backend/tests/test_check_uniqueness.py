from pipeline_doctor.checks import Status

from .conftest import make_events, run_check


def test_unique_column_passes(source):
    make_events(source, [{} for _ in range(20)])
    result, _ = run_check(source, "uniqueness", {"columns": ["order_id"]})
    assert result.status == Status.passed
    assert result.metrics[0].value == 0


def test_duplicates_fail_with_samples(source):
    rows = [{} for _ in range(10)] + [{"order_id": "O1"}, {"order_id": "O1"}, {"order_id": "O2"}]
    make_events(source, rows)
    result, _ = run_check(source, "uniqueness", {"columns": ["order_id"]})
    assert result.status == Status.failed
    assert result.details == {"duplicate_keys": 2, "extra_rows": 3}
    assert {r["order_id"] for r in result.sample_rows} == {"O1", "O2"}


def test_composite_key(source):
    rows = [{"order_id": "A", "category": "books"}, {"order_id": "A", "category": "toys"},
            {"order_id": "B", "category": "books"}, {"order_id": "B", "category": "books"}]
    make_events(source, rows)
    result, _ = run_check(source, "uniqueness", {"columns": ["order_id", "category"]})
    assert result.status == Status.failed
    assert result.details["duplicate_keys"] == 1
    assert {(r["order_id"], r["category"]) for r in result.sample_rows} == {("B", "books")}


def test_allowed_duplicates(source):
    make_events(source, [{"order_id": "X"}, {"order_id": "X"}, {}])
    result, _ = run_check(source, "uniqueness", {"columns": ["order_id"], "max_duplicates": 1})
    assert result.status == Status.passed
