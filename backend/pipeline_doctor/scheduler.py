"""APScheduler setup: one interval job per table."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from apscheduler.schedulers.background import BackgroundScheduler

from pipeline_doctor.config import AppConfig
from pipeline_doctor.runner import Runner

log = logging.getLogger(__name__)


class CheckScheduler:
    def __init__(self, runner: Runner, config: AppConfig):
        self.runner = runner
        self.config = config
        self.scheduler = BackgroundScheduler(
            timezone="UTC",
            job_defaults={
                # If a run is late (slow database, laptop asleep), run once, not N times.
                "coalesce": True,
                # Never run the same table twice at the same time.
                "max_instances": 1,
                "misfire_grace_time": 60,
            },
        )

    def start(self) -> None:
        now = datetime.now(UTC)
        for i, table in enumerate(self.config.tables):
            self.scheduler.add_job(
                self._run,
                "interval",
                seconds=table.schedule_seconds,
                args=[table.key],
                id=f"table:{table.key}",
                name=f"checks for {table.key}",
                # Stagger the first runs so all tables do not hit the database at once.
                next_run_time=now + timedelta(seconds=2 + i * 2),
                replace_existing=True,
            )
        self.scheduler.start()
        log.info("scheduler started with %d table job(s)", len(self.config.tables))

    def _run(self, table_key: str) -> None:
        try:
            outcomes = self.runner.run_table(table_key)
            failing = [o.check_name for o in outcomes if o.status in ("fail", "error")]
            log.info("ran %d checks on %s, failing: %s", len(outcomes), table_key,
                     ", ".join(failing) or "none")
        except Exception:
            log.exception("run for %s failed", table_key)

    def next_runs(self) -> dict[str, datetime | None]:
        out: dict[str, datetime | None] = {}
        for job in self.scheduler.get_jobs():
            out[job.id.removeprefix("table:")] = job.next_run_time
        return out

    def shutdown(self) -> None:
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)
