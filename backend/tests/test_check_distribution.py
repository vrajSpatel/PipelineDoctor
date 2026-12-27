from datetime import timedelta

from pipeline_doctor.checks import Status

from .conftest import NOW, make_events, minutes_ago, run_check


def test_learns_categories_then_flags_unseen(source):
    make_events(source, [{"category": c} for c in ["books", "toys", "home"] * 3])
    params = {"category_columns": ["category"]}
    first, state = run_check(source, "distribution", params)
    assert first.status == Status.passed
    assert state["known_values"]["category"] == ["books", "home", "toys"]

    make_events(source, [{"category": c} for c in ["books", "toys", "UNKNOWN"]])
    result, _ = run_check(source, "distribution", params, state=state)
    assert result.status == Status.failed
    assert "UNKNOWN" in result.message
    assert [r["category"] for r in result.sample_rows] == ["UNKNOWN"]


def test_allowed_values_from_config(source):
    make_events(source, [{"category": "books"}, {"category": "games"}])
    result, state = run_check(source, "distribution", {
        "category_columns": ["category"], "allowed_values": {"category": ["books"]}})
    assert result.status == Status.failed
    assert state.get("known_values") == {}  # nothing learned when values are listed


def test_unseen_values_only_in_recent_window(source):
    rows = [{"category": "books", "updated_at": minutes_ago(1)},
            {"category": "toys", "updated_at": minutes_ago(90)}]
    make_events(source, rows)
    state = {"known_values": {"category": ["books"]}}
    params = {"category_columns": ["category"], "recent_minutes": 10}
    result, _ = run_check(source, "distribution", params, state=state)
    assert result.status == Status.passed


def test_numeric_bounds(source):
    make_events(source, [{"amount": 10.0}, {"amount": -5.0}, {"amount": 12.0}])
    result, _ = run_check(source, "distribution", {
        "numeric_columns": ["amount"], "bounds": {"amount": {"min": 0}}})
    assert result.status == Status.failed
    assert "min -5 below 0" in result.message
    assert [r["amount"] for r in result.sample_rows] == [-5.0]
    names = {m.name for m in result.metrics}
    assert names == {"amount.mean", "amount.min", "amount.max"}


def test_numeric_mean_shift(source):
    make_events(source, [{"amount": 100.0} for _ in range(10)])
    history = {"amount.mean": [(NOW - timedelta(minutes=i), 10.0 + (i % 2) * 0.2)
                               for i in range(10)]}
    result, _ = run_check(source, "distribution", {"numeric_columns": ["amount"]},
                          history=history)
    assert result.status == Status.failed
    assert "mean shifted" in result.message


def test_small_wobble_in_a_steady_mean_is_not_a_shift(source):
    # History means barely move (68.0 to 68.3); a 5% change must not count as a shift.
    make_events(source, [{"amount": 64.8} for _ in range(10)])
    history = {"amount.mean": [(NOW - timedelta(minutes=i), 68.0 + (i % 4) * 0.1)
                               for i in range(14)]}
    result, _ = run_check(source, "distribution", {"numeric_columns": ["amount"]},
                          history=history)
    assert result.status == Status.passed


def test_high_cardinality_column_is_an_error(source):
    make_events(source, [{} for _ in range(10)])
    result, _ = run_check(source, "distribution", {"category_columns": ["order_id"],
                                                   "max_distinct": 5})
    assert result.status == Status.error
