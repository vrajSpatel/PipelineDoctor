"""Runtime settings read from environment variables (and a local .env file)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]


def _bool(value: str | None, default: bool) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _int(value: str | None, default: int) -> int:
    if value is None or value.strip() == "":
        return default
    return int(value)


@dataclass(frozen=True)
class Settings:
    database_url: str
    config_path: Path
    scheduler_enabled: bool
    dashboard_url: str
    discord_webhook_url: str
    slack_webhook_url: str
    alert_rate_limit_max: int
    alert_rate_limit_window_seconds: int
    alert_timeout_seconds: float
    sample_rows_limit: int
    mask_sensitive: bool
    cors_origins: list[str] = field(default_factory=list)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    load_dotenv(REPO_ROOT / ".env", override=False)
    env = os.environ
    config_path = Path(env.get("PD_CONFIG_PATH", str(REPO_ROOT / "config" / "pipeline_doctor.yaml")))
    cors = [o.strip() for o in env.get("PD_CORS_ORIGINS", "http://localhost:5173").split(",")]
    return Settings(
        database_url=env.get("PD_DATABASE_URL", f"sqlite:///{REPO_ROOT / 'pipeline_doctor.db'}"),
        config_path=config_path,
        scheduler_enabled=_bool(env.get("PD_SCHEDULER_ENABLED"), True),
        dashboard_url=env.get("PD_DASHBOARD_URL", "http://localhost:8080").rstrip("/"),
        discord_webhook_url=env.get("DISCORD_WEBHOOK_URL", "").strip(),
        slack_webhook_url=env.get("SLACK_WEBHOOK_URL", "").strip(),
        alert_rate_limit_max=_int(env.get("PD_ALERT_RATE_LIMIT_MAX"), 4),
        alert_rate_limit_window_seconds=_int(env.get("PD_ALERT_RATE_LIMIT_WINDOW_SECONDS"), 900),
        alert_timeout_seconds=float(env.get("PD_ALERT_TIMEOUT_SECONDS", "5")),
        sample_rows_limit=_int(env.get("PD_SAMPLE_ROWS_LIMIT"), 10),
        mask_sensitive=_bool(env.get("PD_MASK_SENSITIVE"), True),
        cors_origins=[o for o in cors if o],
    )
