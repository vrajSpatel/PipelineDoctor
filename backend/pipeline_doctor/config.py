"""Load and validate the YAML file that lists datasources, tables and checks.

Example:

    datasources:
      shop:
        url: ${SHOP_DATABASE_URL}
    tables:
      - datasource: shop
        table: orders
        timestamp_column: updated_at
        checks:
          - type: freshness
            max_age_minutes: 3

Every key of a check that is not one of the common keys (type, name, severity,
description, enabled) is a parameter of that check type and is validated by the
check's own pydantic ``Params`` model, so a typo fails at startup instead of at
3 a.m.
"""

from __future__ import annotations

import os
import re
from enum import StrEnum
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

ENV_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")
COMMON_CHECK_KEYS = {"type", "name", "severity", "description", "enabled"}
PASSWORD_IN_URL = re.compile(r"(://[^:/@]+:)([^@]+)(@)")


class ConfigError(ValueError):
    """Raised when the YAML config is invalid. The message says where."""


class Severity(StrEnum):
    critical = "critical"
    warning = "warning"


def interpolate_env(value: Any) -> Any:
    """Replace ${VAR} and ${VAR:-default} in every string of a parsed YAML tree."""
    if isinstance(value, str):

        def repl(match: re.Match[str]) -> str:
            name, default = match.group(1), match.group(2)
            if name in os.environ:
                return os.environ[name]
            if default is not None:
                return default
            raise ConfigError(f"environment variable {name} is not set")

        return ENV_PATTERN.sub(repl, value)
    if isinstance(value, list):
        return [interpolate_env(v) for v in value]
    if isinstance(value, dict):
        return {k: interpolate_env(v) for k, v in value.items()}
    return value


def redact_url(url: str) -> str:
    return PASSWORD_IN_URL.sub(r"\1***\3", url)


class DatasourceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str
    description: str | None = None


class CheckConfig(BaseModel):
    """Common fields of every check. ``params`` holds the validated, type-specific part."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    type: str
    name: str
    severity: Severity = Severity.critical
    description: str | None = None
    enabled: bool = True
    params: Any = None  # instance of the check class's Params model
    raw: dict[str, Any] = Field(default_factory=dict)


class TableConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    datasource: str
    table: str
    schema_name: str | None = Field(default=None, alias="schema")
    key: str = ""
    description: str | None = None
    owner: str | None = None
    timestamp_column: str | None = None
    sensitive_columns: list[str] = Field(default_factory=list)
    schedule_seconds: int | None = None
    checks: list[CheckConfig] = Field(default_factory=list)
    raw_yaml: str = ""

    @field_validator("schedule_seconds")
    @classmethod
    def _positive(cls, v: int | None) -> int | None:
        if v is not None and v < 5:
            raise ValueError("schedule_seconds must be at least 5")
        return v

    def check(self, name: str) -> CheckConfig:
        for c in self.checks:
            if c.name == name:
                return c
        raise KeyError(name)


class Defaults(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schedule_seconds: int = 60


class AppConfig(BaseModel):
    datasources: dict[str, DatasourceConfig]
    defaults: Defaults = Field(default_factory=Defaults)
    tables: list[TableConfig]
    raw_text: str = ""

    def table(self, key: str) -> TableConfig:
        for t in self.tables:
            if t.key == key:
                return t
        raise KeyError(key)


def _parse_check(raw: dict[str, Any], where: str) -> CheckConfig:
    from pipeline_doctor.checks import get_check_class

    if not isinstance(raw, dict) or "type" not in raw:
        raise ConfigError(f"{where}: every check needs a 'type'")
    check_type = raw["type"]
    try:
        cls = get_check_class(check_type)
    except KeyError as exc:
        raise ConfigError(f"{where}: unknown check type '{check_type}'") from exc

    param_values = {k: v for k, v in raw.items() if k not in COMMON_CHECK_KEYS}
    try:
        params = cls.Params(**param_values)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in err['loc']) or 'params'}: {err['msg']}"
            for err in exc.errors()
        )
        raise ConfigError(f"{where} ({check_type}): {problems}") from exc

    try:
        return CheckConfig(
            type=check_type,
            name=raw.get("name") or check_type,
            severity=raw.get("severity", Severity.critical),
            description=raw.get("description"),
            enabled=raw.get("enabled", True),
            params=params,
            raw=raw,
        )
    except ValidationError as exc:
        raise ConfigError(f"{where}: {exc.errors()[0]['msg']}") from exc


def parse_config(text: str) -> AppConfig:
    try:
        raw_doc = yaml.safe_load(text) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"YAML syntax error: {exc}") from exc
    if not isinstance(raw_doc, dict):
        raise ConfigError("top level of the config must be a mapping")

    doc = interpolate_env(raw_doc)
    raw_tables = raw_doc.get("tables") or []

    try:
        datasources = {
            name: DatasourceConfig(**(cfg or {}))
            for name, cfg in (doc.get("datasources") or {}).items()
        }
        defaults = Defaults(**(doc.get("defaults") or {}))
    except ValidationError as exc:
        raise ConfigError(f"datasources/defaults: {exc.errors()[0]['msg']}") from exc
    if not datasources:
        raise ConfigError("config needs at least one datasource")

    tables: list[TableConfig] = []
    seen_keys: set[str] = set()
    for i, (raw_table, table_doc) in enumerate(zip(raw_tables, doc.get("tables") or [], strict=True)):
        if not isinstance(table_doc, dict):
            raise ConfigError(f"tables[{i}] must be a mapping")
        label = f"tables[{i}] ({table_doc.get('table', '?')})"
        checks_raw = table_doc.get("checks") or []
        checks: list[CheckConfig] = []
        names: set[str] = set()
        for j, check_raw in enumerate(checks_raw):
            check = _parse_check(check_raw, f"{label}.checks[{j}]")
            if check.name in names:
                raise ConfigError(
                    f"{label}.checks[{j}]: duplicate check name '{check.name}', give it a 'name'"
                )
            names.add(check.name)
            checks.append(check)

        fields = {k: v for k, v in table_doc.items() if k != "checks"}
        try:
            table = TableConfig(**fields, checks=checks)
        except ValidationError as exc:
            err = exc.errors()[0]
            raise ConfigError(f"{label}: {'.'.join(map(str, err['loc']))}: {err['msg']}") from exc

        if table.datasource not in datasources:
            raise ConfigError(f"{label}: unknown datasource '{table.datasource}'")
        table.key = table.key or f"{table.datasource}.{table.table}"
        if table.key in seen_keys:
            raise ConfigError(f"{label}: duplicate table key '{table.key}'")
        seen_keys.add(table.key)
        table.schedule_seconds = table.schedule_seconds or defaults.schedule_seconds
        table.raw_yaml = yaml.safe_dump(raw_table, sort_keys=False, default_flow_style=False)
        tables.append(table)

    return AppConfig(datasources=datasources, defaults=defaults, tables=tables, raw_text=text)


def load_config(path: str | Path) -> AppConfig:
    path = Path(path)
    if not path.exists():
        raise ConfigError(f"config file not found: {path}")
    return parse_config(path.read_text(encoding="utf-8"))
