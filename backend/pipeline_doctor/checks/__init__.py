"""Check registry. Importing this package registers every built-in check type."""

from __future__ import annotations

from pipeline_doctor.checks.base import (
    Check,
    CheckContext,
    CheckParams,
    CheckResult,
    ColumnMissing,
    HistoryPoint,
    Metric,
    Status,
)

_REGISTRY: dict[str, type[Check]] = {}


def register_check(cls: type[Check]) -> type[Check]:
    if not getattr(cls, "type", None):
        raise TypeError(f"{cls.__name__} needs a 'type' class attribute")
    if cls.type in _REGISTRY and _REGISTRY[cls.type] is not cls:
        raise ValueError(f"check type '{cls.type}' is already registered")
    _REGISTRY[cls.type] = cls
    return cls


def get_check_class(check_type: str) -> type[Check]:
    return _REGISTRY[check_type]


def check_types() -> list[str]:
    return sorted(_REGISTRY)


# Built-in checks register themselves on import.
from pipeline_doctor.checks import (  # noqa: E402,F401
    completeness,
    custom_sql,
    distribution,
    freshness,
    schema_drift,
    uniqueness,
    volume,
)

__all__ = [
    "Check",
    "CheckContext",
    "CheckParams",
    "CheckResult",
    "ColumnMissing",
    "HistoryPoint",
    "Metric",
    "Status",
    "check_types",
    "get_check_class",
    "register_check",
]
