# Pipeline Doctor: Build Plan

Pipeline Doctor watches tables in one or more databases and opens an incident when the data looks wrong. This file is the build plan: milestones, folder layout, the check interface and the metadata schema.

## Milestones

Each milestone is small enough to build and test in one sitting. After each one: `pytest`, `ruff check .`, then commit.

| # | Milestone | Done when |
|---|-----------|-----------|
| 1 | Project skeleton: `pyproject.toml`, settings from `.env`, YAML config loader with validation, metadata models | `pytest` runs, config errors are reported with the table and check name |
| 2 | Check framework: base class, registry, result types, freshness + volume (fixed threshold) | Unit tests pass on SQLite and DuckDB |
| 3 | Anomaly detection: z-score on the last 14 runs and a day-of-week baseline, history store that skips anomalous points | Pure-function tests for all three methods |
| 4 | Remaining checks: schema drift, completeness, uniqueness, distribution, custom SQL | One test file per check |
| 5 | Runner + incidents: open / acknowledged / resolved, repeat failures attach to the open incident, sample rows with masking | Lifecycle tests pass |
| 6 | Alerts: Discord and Slack webhooks, rate limit per check | Tests with a mocked HTTP transport |
| 7 | Scheduler + REST API (FastAPI) + CLI | API tests with `TestClient` |
| 8 | Demo pipeline: seasonal order generator, `chaos.py` (7 failure modes, each undoable), demo runner that times detection | Chaos apply/undo tests on SQLite |
| 9 | React dashboard: health grid, table page with charts and expected-range bands, incidents, config viewer | Vitest tests pass, `npm run build` works |
| 10 | Docker Compose, GitHub Actions CI, volume backtest, docs (README, METRICS, INTERVIEW_NOTES) | `docker compose up` brings everything up, CI green |

## Folder structure

```
pipeline-doctor/
├── backend/
│   ├── pipeline_doctor/
│   │   ├── settings.py          # env vars (.env)
│   │   ├── config.py            # YAML loader + pydantic validation
│   │   ├── db.py                # metadata store engine and sessions
│   │   ├── models.py            # SQLAlchemy ORM models (metadata schema)
│   │   ├── sources.py           # connections to monitored databases
│   │   ├── anomaly.py           # fixed threshold, z-score, day-of-week baseline
│   │   ├── checks/              # one module per check type + base.py + registry
│   │   ├── history.py           # metric history + per-check state
│   │   ├── runner.py            # runs all checks for one table
│   │   ├── incidents.py         # incident lifecycle, sample masking
│   │   ├── alerts.py            # Discord / Slack webhooks + rate limit
│   │   ├── scheduler.py         # APScheduler jobs, one per table
│   │   ├── api/                 # FastAPI app, routes, response schemas
│   │   └── cli.py               # serve, run-once, validate-config, list-tables
│   ├── tests/
│   └── Dockerfile
├── demo/
│   ├── seasonality.py           # daily + weekly order pattern
│   ├── shop_schema.py           # demo tables (customers, orders, daily_sales)
│   ├── generator.py             # writes orders every minute
│   ├── chaos.py                 # breaks the pipeline on purpose
│   ├── run_demo.py              # runs every chaos command, times detection
│   └── backtest_volume.py       # false alerts per day for each volume method
├── frontend/                    # React + Vite + Tailwind + Recharts
├── config/pipeline_doctor.yaml  # datasources, tables and checks
├── docker/                      # Postgres init script, nginx config
├── docker-compose.yml
└── .github/workflows/ci.yml
```

## Check interface

Every check is a class with the same shape. Adding a new check type means writing one class and one test.

```python
@register_check
class FreshnessCheck(Check):
    type = "freshness"

    class Params(CheckParams):          # pydantic model, unknown keys rejected
        column: str | None = None       # falls back to the table's timestamp_column
        max_age_minutes: float

    def run(self, ctx: CheckContext) -> CheckResult:
        ...
```

`CheckContext` gives the check everything it needs and nothing else:

- `ctx.conn`: SQLAlchemy connection to the monitored database
- `ctx.table`: the reflected `sqlalchemy.Table` (so queries are built with SQLAlchemy Core and work on PostgreSQL, MySQL, SQLite and DuckDB)
- `ctx.table_config`: the YAML block for this table
- `ctx.now`: the current time (injected, so tests can control it)
- `ctx.history(metric, limit=..., since=...)`: past values of a metric, skipping points from failed runs
- `ctx.state`: a small JSON dict the check can keep between runs (schema baseline, known category values)

`CheckResult` carries: `status` (pass / fail / error), `message`, `observed`, `expected`, `metrics` (each with an optional expected range `lower`/`upper` for the chart band), `sample_rows` and `details`.

## Metadata schema (PostgreSQL)

| Table | Purpose | Key columns |
|-------|---------|-------------|
| `check_runs` | One row per check execution | table_key, check_name, check_type, status, observed, expected, message, details (JSON), started_at, duration_ms |
| `metric_points` | Metric history used for baselines and charts | table_key, check_name, metric, value, lower, upper, status, observed_at |
| `check_state` | Small JSON state per check | table_key, check_name, state (JSON), updated_at |
| `incidents` | One row per incident | table_key, check_name, check_type, severity, status (open / acknowledged / resolved), title, observed, expected, sample_rows (JSON), failure_count, opened_at, last_failed_at, acknowledged_at, resolved_at, resolved_by |
| `incident_events` | Timeline for each incident | incident_id, kind (opened, failed_again, acknowledged, resolved, alert_sent, alert_failed, alert_suppressed), message, created_at |
| `alert_log` | Every alert attempt, used for rate limiting | incident_id, table_key, check_name, channel, event, status, error, created_at |

## Demo

- `generator.py` writes a batch of fake orders every minute. The batch size follows a daily curve (night low, lunch and evening peaks) and a weekly curve (busier weekends).
- `chaos.py` commands: `stall`, `drop-column`, `rename-column`, `null-flood`, `duplicate-burst`, `volume-crash`, `bad-category`. Each has `--undo`. The generator reads a small `pipeline_control` table so chaos can change its behaviour without restarting it.
- `run_demo.py` runs each command, waits for the matching incident, records the detection time, undoes the command and waits for the incident to resolve.
