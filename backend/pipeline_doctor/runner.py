"""Runs every check of one table and records what happened."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from functools import partial

from sqlalchemy.exc import NoSuchTableError, SQLAlchemyError
from sqlalchemy.orm import Session

from pipeline_doctor.alerts import AlertSender
from pipeline_doctor.checks import ColumnMissing, get_check_class
from pipeline_doctor.checks.base import CheckContext, CheckResult, Status
from pipeline_doctor.config import AppConfig, TableConfig
from pipeline_doctor.db import MetadataStore
from pipeline_doctor.history import get_state, load_history, save_state
from pipeline_doctor.incidents import AlertRequest, process_result
from pipeline_doctor.models import CheckRun, MetricPoint, utcnow
from pipeline_doctor.sources import SourceRegistry, reflect_table

log = logging.getLogger(__name__)

# Built-in check that every table gets: can we connect and does the table exist?
AVAILABILITY_CHECK = "table_available"
AVAILABILITY_TYPE = "availability"


@dataclass
class RunOutcome:
    check_name: str
    check_type: str
    status: str
    message: str
    duration_ms: float


def _short_error(exc: Exception) -> str:
    text = str(getattr(exc, "orig", None) or exc).strip().splitlines()[0]
    return text[:300]


class Runner:
    def __init__(
        self,
        config: AppConfig,
        store: MetadataStore,
        sources: SourceRegistry,
        *,
        alert_sender: AlertSender | None = None,
        sample_limit: int = 10,
        mask_sensitive: bool = True,
        clock: Callable[[], datetime] = utcnow,
    ):
        self.config = config
        self.store = store
        self.sources = sources
        self.alert_sender = alert_sender
        self.sample_limit = sample_limit
        self.mask_sensitive = mask_sensitive
        self.clock = clock
        self._locks: dict[str, threading.Lock] = {t.key: threading.Lock() for t in config.tables}

    def run_all(self) -> dict[str, list[RunOutcome]]:
        return {t.key: self.run_table(t.key) for t in self.config.tables}

    def run_table(self, table_key: str) -> list[RunOutcome]:
        cfg = self.config.table(table_key)
        # A manual "run now" and the scheduler must not run the same table at once,
        # or both could open an incident for the same failure.
        with self._locks[table_key]:
            outcomes, alerts = self._run_locked(cfg)
        for req in alerts:
            self._send(req)
        return outcomes

    def _send(self, req: AlertRequest) -> None:
        if self.alert_sender is None:
            return
        try:
            self.alert_sender.send(req)
        except Exception:  # alerts must never break the check loop
            log.exception("sending alert for incident %s failed", req.incident_id)

    def _run_locked(self, cfg: TableConfig) -> tuple[list[RunOutcome], list[AlertRequest]]:
        now = self.clock()
        outcomes: list[RunOutcome] = []
        alerts: list[AlertRequest] = []

        with self.store.session() as s:

            def record(name: str, ctype: str, severity: str, result: CheckResult, ms: float):
                alert = self._record(s, cfg, name, ctype, severity, result, now, ms)
                outcomes.append(RunOutcome(name, ctype, result.status.value, result.message, ms))
                if alert:
                    alerts.append(alert)

            t0 = time.perf_counter()
            try:
                conn = self.sources.connect(cfg.datasource)
            except Exception as exc:
                record(AVAILABILITY_CHECK, AVAILABILITY_TYPE, "critical",
                       CheckResult.error(f"cannot connect to '{cfg.datasource}': "
                                         f"{_short_error(exc)}"),
                       _ms(t0))
                return outcomes, alerts

            with conn:
                try:
                    table = reflect_table(conn, cfg.table, cfg.schema_name)
                    conn.rollback()
                except NoSuchTableError:
                    record(AVAILABILITY_CHECK, AVAILABILITY_TYPE, "critical",
                           CheckResult.error(f"table '{cfg.table}' not found"), _ms(t0))
                    return outcomes, alerts
                except SQLAlchemyError as exc:
                    record(AVAILABILITY_CHECK, AVAILABILITY_TYPE, "critical",
                           CheckResult.error(f"cannot read table: {_short_error(exc)}"),
                           _ms(t0))
                    return outcomes, alerts

                record(AVAILABILITY_CHECK, AVAILABILITY_TYPE, "critical",
                       CheckResult.ok(f"{len(table.columns)} columns"), _ms(t0))

                for check_cfg in cfg.checks:
                    if not check_cfg.enabled:
                        continue
                    check = get_check_class(check_cfg.type)(check_cfg.params)
                    state = get_state(s, cfg.key, check_cfg.name)
                    before = repr(state)
                    ctx = CheckContext(
                        conn=conn, table=table, table_config=cfg, check_config=check_cfg,
                        now=now, history_fn=partial(load_history, s, cfg.key, check_cfg.name),
                        state=state, sample_limit=self.sample_limit,
                    )
                    t0 = time.perf_counter()
                    try:
                        result = check.run(ctx)
                    except ColumnMissing as exc:
                        result = CheckResult.error(str(exc))
                    except SQLAlchemyError as exc:
                        result = CheckResult.error(f"query failed: {_short_error(exc)}")
                    except Exception as exc:
                        log.exception("check %s/%s crashed", cfg.key, check_cfg.name)
                        result = CheckResult.error(f"{type(exc).__name__}: {_short_error(exc)}")
                    finally:
                        # One short read transaction per check: a failed statement on
                        # PostgreSQL would otherwise poison every check after it.
                        conn.rollback()
                    if repr(state) != before:
                        save_state(s, cfg.key, check_cfg.name, state)
                    record(check_cfg.name, check_cfg.type, check_cfg.severity.value, result,
                           _ms(t0))
        return outcomes, alerts

    def _record(
        self, s: Session, cfg: TableConfig, name: str, ctype: str, severity: str,
        result: CheckResult, now: datetime, duration_ms: float,
    ) -> AlertRequest | None:
        s.add(CheckRun(
            table_key=cfg.key, check_name=name, check_type=ctype, severity=severity,
            status=result.status.value, message=result.message, observed=result.observed,
            expected=result.expected, details=result.details, started_at=now,
            duration_ms=round(duration_ms, 2),
        ))
        point_status = "pass" if result.status == Status.passed else "fail"
        for m in result.metrics:
            s.add(MetricPoint(
                table_key=cfg.key, check_name=name, metric=m.name, value=float(m.value),
                lower=m.lower, upper=m.upper, status=point_status, observed_at=now,
            ))
        return process_result(
            s, table_key=cfg.key, check_name=name, check_type=ctype, severity=severity,
            result=result, now=now, sensitive_columns=cfg.sensitive_columns,
            mask_sensitive=self.mask_sensitive, sample_limit=self.sample_limit,
        )

    def accept_schema(self, table_key: str, check_name: str) -> dict:
        """Make the live schema the new baseline for a schema_drift check."""
        cfg = self.config.table(table_key)
        check = cfg.check(check_name)
        if check.type != "schema_drift":
            raise ValueError(f"'{check_name}' is not a schema_drift check")
        with self._locks[table_key], self.store.session() as s:
            state = get_state(s, table_key, check_name)
            if not state.get("current"):
                raise ValueError("no schema has been captured yet; run the check first")
            state["baseline"] = state["current"]
            state["baseline_at"] = self.clock().isoformat()
            save_state(s, table_key, check_name, state)
            return {"baseline_columns": len(state["baseline"]), "baseline_at": state["baseline_at"]}


def _ms(t0: float) -> float:
    return (time.perf_counter() - t0) * 1000.0
