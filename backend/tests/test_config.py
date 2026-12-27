import pytest

from pipeline_doctor.config import ConfigError, parse_config, redact_url
from pipeline_doctor.settings import REPO_ROOT

VALID = """
datasources:
  shop:
    url: ${TEST_SHOP_URL:-sqlite:///x.db}
tables:
  - datasource: shop
    table: orders
    timestamp_column: updated_at
    checks:
      - type: freshness
        max_age_minutes: 5
      - type: volume
        name: vol
        method: fixed
        min_rows: 10
"""


def test_parses_valid_config():
    cfg = parse_config(VALID)
    table = cfg.tables[0]
    assert table.key == "shop.orders"
    assert table.schedule_seconds == 60
    assert [c.name for c in table.checks] == ["freshness", "vol"]
    assert table.checks[0].params.max_age_minutes == 5
    assert "max_age_minutes: 5" in table.raw_yaml


def test_env_interpolation_and_default(monkeypatch):
    assert parse_config(VALID).datasources["shop"].url == "sqlite:///x.db"
    monkeypatch.setenv("TEST_SHOP_URL", "postgresql://u:p@db/shop")
    assert parse_config(VALID).datasources["shop"].url == "postgresql://u:p@db/shop"


def test_raw_yaml_keeps_placeholders_not_secrets(monkeypatch):
    monkeypatch.setenv("TEST_SHOP_URL", "postgresql://u:secret@db/shop")
    cfg = parse_config(VALID)
    assert "secret" not in cfg.tables[0].raw_yaml


def test_missing_env_var_is_an_error():
    text = VALID.replace("${TEST_SHOP_URL:-sqlite:///x.db}", "${PD_SURELY_NOT_SET}")
    with pytest.raises(ConfigError, match="PD_SURELY_NOT_SET"):
        parse_config(text)


def test_typo_in_check_param_names_table_and_check():
    text = VALID.replace("max_age_minutes: 5", "max_age_minuts: 5")
    with pytest.raises(ConfigError) as exc:
        parse_config(text)
    msg = str(exc.value)
    assert "orders" in msg and "freshness" in msg and "max_age_minuts" in msg


def test_unknown_check_type():
    with pytest.raises(ConfigError, match="unknown check type 'freshnes'"):
        parse_config(VALID.replace("type: freshness", "type: freshnes"))


def test_duplicate_check_names_rejected():
    text = VALID.replace("name: vol", "name: freshness")
    with pytest.raises(ConfigError, match="duplicate check name"):
        parse_config(text)


def test_unknown_datasource():
    with pytest.raises(ConfigError, match="unknown datasource"):
        parse_config(VALID.replace("- datasource: shop", "- datasource: nope"))


def test_fixed_volume_needs_bounds():
    text = VALID.replace("        min_rows: 10\n", "")
    with pytest.raises(ConfigError, match="min_rows"):
        parse_config(text)


def test_redact_url():
    assert redact_url("postgresql+psycopg://pd:hunter2@db:5432/x") == \
        "postgresql+psycopg://pd:***@db:5432/x"
    assert redact_url("sqlite:///shop.db") == "sqlite:///shop.db"


def test_shipped_config_is_valid():
    from pipeline_doctor.config import load_config

    cfg = load_config(REPO_ROOT / "config" / "pipeline_doctor.yaml")
    assert len(cfg.tables) == 3
    assert {c.type for t in cfg.tables for c in t.checks} == {
        "freshness", "volume", "schema_drift", "completeness", "uniqueness",
        "distribution", "custom_sql",
    }
