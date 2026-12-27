# Pipeline Doctor

**A small data observability service. It watches database tables, opens an incident when data goes stale, row counts drop, columns change or nulls spike, and posts the alert to Discord or Slack.**

Python · FastAPI · SQLAlchemy · APScheduler · PostgreSQL · React · Recharts · Tailwind · Docker · GitHub Actions

> **GIF placeholder: chaos demo.** Record the dashboard while `python -m demo.run_demo` runs (tables turn red, incidents open, then resolve) and save it as `docs/chaos-demo.gif`.

![Table health while two failures are injected](docs/screenshots/health-grid.png)

---

## The problem

Data pipelines rarely crash loudly. More often a loader quietly stops, an upstream team renames a column, a retry writes every order twice, or a bug fills a column with NULLs. Nothing errors, but every dashboard and model built on that table is now wrong, and people find out days later from a confused stakeholder.

Data observability tools catch this by measuring the data itself on a schedule and alerting when it stops looking normal. Pipeline Doctor is a compact version of that idea, built to show the whole loop: checks, anomaly detection, incidents, alerts and a dashboard. It ships with a chaos script that breaks a demo pipeline in seven different ways so you can watch it catch each one.

## What it checks

| Check | Question it answers | Example failure |
|-------|---------------------|-----------------|
| **Freshness** | Is the newest data recent enough? | `max(updated_at)` is 12 minutes old, limit is 2 |
| **Volume** | Did the latest load bring the usual number of rows? | 2 rows instead of about 31 |
| **Schema drift** | Were columns added, removed, renamed or retyped? | `channel` renamed to `sales_channel` |
| **Completeness** | Are key columns filled in (null rate)? | `customer_id` is NULL in 14% of new rows |
| **Uniqueness** | Does each key appear once? | 6 `order_id`s written twice |
| **Distribution** | Do the values look normal? | a category the shop does not sell, average amount jumped |
| **Custom SQL** | Does a business rule hold? | `SELECT * FROM orders WHERE amount < 0` returns rows |

Volume uses three methods that you can compare: a **fixed threshold**, a **z-score** against the last 14 runs, and a **day-of-week baseline** that compares 3 p.m. on a Monday with earlier Mondays at 3 p.m.

## Architecture

```mermaid
flowchart LR
    subgraph demo["Demo pipeline"]
        GEN["generator.py<br/>orders every minute"]
        CHAOS["chaos.py<br/>7 failure modes"]
    end
    SHOP[("PostgreSQL<br/>shop")]
    GEN -->|INSERT batches| SHOP
    CHAOS -->|ALTER TABLE / control flags| SHOP

    subgraph pd["Pipeline Doctor (FastAPI process)"]
        YAML["pipeline_doctor.yaml"]
        SCHED["APScheduler<br/>one job per table"]
        RUN["Runner"]
        CHECKS["Checks<br/>freshness · volume · schema<br/>completeness · uniqueness<br/>distribution · custom SQL"]
        INC["Incident manager<br/>open / ack / resolve"]
        ALERT["Alert sender<br/>rate limited"]
        API["REST API"]
        YAML --> SCHED --> RUN --> CHECKS
        RUN --> INC --> ALERT
    end
    CHECKS -->|"SQLAlchemy Core (read only)"| SHOP
    META[("PostgreSQL<br/>metadata store")]
    RUN -->|runs, metric history| META
    INC --> META
    API --> META
    ALERT -->|webhook| DISCORD["Discord"]
    ALERT -->|webhook| SLACK["Slack"]
    UI["React dashboard"] -->|/api| API
```

Checks build their queries with SQLAlchemy Core on the table's reflected columns, so the same check code runs on PostgreSQL, SQLite and DuckDB (each tested). Results and history live in a separate metadata database, so the monitoring user only needs read access to the monitored one.

## Stack

| Layer | Tools |
|-------|-------|
| Backend | Python 3.11+, FastAPI, SQLAlchemy 2.0, APScheduler, Pydantic, httpx |
| Databases | PostgreSQL 16 (metadata + demo), SQLite, DuckDB (MySQL driver included, not yet tested) |
| Frontend | React 19, React Router, Recharts, Tailwind CSS 4, Vite |
| Alerts | Discord and Slack incoming webhooks |
| Tests | pytest, testcontainers (throwaway PostgreSQL), Vitest, Testing Library |
| Ops | Docker Compose, nginx, GitHub Actions, ruff |

The full list with versions is in [TECHNOLOGIES.txt](TECHNOLOGIES.txt).

## Run it

Needs Docker.

```bash
git clone <your-repo-url> pipeline-doctor && cd pipeline-doctor
cp .env.example .env                      # add Discord/Slack webhook URLs here if you want alerts
docker compose up --build                 # Postgres, demo generator, API, dashboard
# open http://localhost:8080  (API docs: http://localhost:8000/docs)
docker compose exec api python -m demo.run_demo   # in a second terminal: break and fix the pipeline 7 ways
```

Break things by hand instead:

```bash
docker compose exec api python -m demo.chaos null-flood          # watch shop.orders turn red
docker compose exec api python -m demo.chaos null-flood --undo   # and green again
docker compose exec api python -m demo.chaos status
```

<details>
<summary><b>Run without Docker</b> (SQLite instead of PostgreSQL)</summary>

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m demo.generator                               # terminal 1: writes shop.db every minute
python -m pipeline_doctor serve                        # terminal 2: API + scheduler on :8000
cd frontend && npm install && npm run dev              # terminal 3: dashboard on :5173
python -m demo.run_demo                                # terminal 4: the chaos demo
```

With no `PD_DATABASE_URL` / `SHOP_DATABASE_URL` set, both databases are SQLite files in the repo folder (git-ignored). If you run `npm run build` once, `pipeline_doctor serve` also serves the dashboard on port 8000.
</details>

## Tests

```bash
pip install -e ".[dev]"
ruff check .
pytest                        # metadata store on a throwaway PostgreSQL if Docker is running, else SQLite
PD_TEST_DB=postgres pytest    # require PostgreSQL (what CI does)
cd frontend && npm test       # Vitest
```

What is covered:

- every check on **SQLite and DuckDB** (and PostgreSQL in CI), pass and fail cases
- the anomaly math: fixed threshold, z-score, day-of-week baseline, one-bad-week resistance, timezones
- the incident lifecycle: open, repeat failures attach, acknowledge, resolve, masking of sensitive columns
- alerts: Discord and Slack payloads, the rate limit for flapping checks, failed webhooks
- the REST API end to end with FastAPI's test client
- **an end-to-end chaos test**: the real generator, the shipped YAML and the runner on a simulated clock; for each of the 7 chaos commands the right check must fail, and pass again after the undo

CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs ruff + pytest on PostgreSQL, Vitest + the production build, and builds the Docker images.

## Results

All numbers come from [METRICS.md](METRICS.md), where each one has the exact command and date.

**Live chaos demo** (2026-12-22, local, SQLite, checks every 30 s, loads every 60 s): **7 of 7 failure types caught**, each by the check it was aimed at, with no false incidents during the run. Every incident closed by itself after the undo.

| Failure injected | Caught by | Detection time | Resolved after undo |
|---|---|---|---|
| stall (loader stops) | freshness | 114.0 s | 59.2 s |
| drop-column | schema | 29.7 s | 29.4 s |
| rename-column | schema | 29.0 s | 29.7 s |
| null-flood | completeness | 59.4 s | 29.0 s |
| duplicate-burst | uniqueness | 29.7 s | 29.4 s |
| volume-crash | volume | 29.1 s | 59.9 s |
| bad-category | category_values | 59.4 s | 29.9 s |

The stall is the slowest on purpose: the freshness limit is 2 minutes, so the data has to go stale first.

**Volume methods compared** (simulated 8 weeks of hourly loads, last 28 days scored, 12 injected 90% drops, 4 seeds):

| Method | False alerts per day | Injected drops caught |
|---|---|---|
| Fixed min/max | 6.79 to 6.93 | 12/12 on every seed |
| Z-score over the last 14 runs | 7.29 to 16.29 | 1/12 to 12/12 |
| Day-of-week baseline (default) | 0 to 0.04 | 12/12 on every seed |

**Tests**: 141 backend tests passing (checks run on SQLite and DuckDB), 12 frontend tests, ruff clean. The PostgreSQL test run needs Docker and is not in these numbers yet.

## Screenshots

| Table page: metric history, expected-range bands, incident markers | Incident: observed vs expected, masked sample rows |
|---|---|
| ![Table detail](docs/screenshots/table-detail.png) | ![Incident detail](docs/screenshots/incident-detail.png) |

## How it works

### Configuration

Everything to watch is in [config/pipeline_doctor.yaml](config/pipeline_doctor.yaml). Each check type validates its own parameters at startup, so a typo fails immediately with the table and check named.

```yaml
datasources:
  shop:
    url: ${SHOP_DATABASE_URL}           # read from the environment, never committed

tables:
  - datasource: shop
    table: orders
    timestamp_column: updated_at
    sensitive_columns: [customer_email] # masked in stored sample rows and alerts
    schedule_seconds: 30
    checks:
      - type: freshness
        max_age_minutes: 2
      - type: volume
        batch_column: loaded_at          # count rows in the latest load
        method: day_of_week              # or fixed / zscore
      - type: completeness
        columns: [customer_id, amount]
        max_null_rate: 0.02
        recent_minutes: 10
      - type: custom_sql
        name: no_negative_amounts
        severity: warning                # warning = yellow, critical (default) = red
        sql: SELECT order_id, amount FROM orders WHERE amount < 0
```

### Incidents

- **Open, Acknowledged, Resolved.** A failing check opens an incident; failures while it is open attach to it (failure count, latest observed value and sample rows) instead of opening new ones; the first passing run resolves it automatically. It can also be acknowledged or resolved from the dashboard.
- Each incident stores the check, the table, **observed vs expected**, and a **sample of bad rows** (10 by default) with sensitive columns replaced by `***` before anything is saved.
- **Alerts** go out on open and on resolve, with a link to the incident page. Each check can send at most 4 alerts per channel in 15 minutes, so a flapping check cannot spam the channel; suppressed alerts still show on the incident timeline.
- A built-in `table_available` check turns "database down" or "table missing" into one clear incident instead of seven errors.

### The demo pipeline and chaos script

`demo/generator.py` writes a batch of fake e-commerce orders every minute. The batch size follows a daily curve (quiet nights, lunch and evening peaks) and a weekly curve (busier weekends), with a little random noise per day. `demo/chaos.py` breaks it on purpose; every command has an `--undo` that also cleans up the bad rows:

| Command | What it does | Caught by |
|---------|--------------|-----------|
| `stall` | the loader stops writing | freshness |
| `drop-column` | drops `orders.coupon_code` | schema drift |
| `rename-column` | renames `orders.channel` to `sales_channel` | schema drift |
| `null-flood` | 60% of new rows get NULL `customer_id` and `amount` | completeness |
| `duplicate-burst` | a quarter of each batch is written twice | uniqueness |
| `volume-crash` | batches shrink to 5% of normal | volume |
| `bad-category` | 30% of new rows get categories never seen before | distribution |

`demo/run_demo.py` runs each one in turn, measures how long the scheduled checks take to open the matching incident, undoes it and waits for the incident to resolve. `demo/backtest_volume.py` compares the three volume methods on 8 simulated weeks.

### REST API

Interactive docs at `http://localhost:8000/docs`.

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/api/summary` | counts of green / yellow / red tables and active incidents |
| GET | `/api/tables` | every table with its health and latest check results |
| GET | `/api/tables/{key}` | one table, its checks and available metrics |
| GET | `/api/tables/{key}/metrics?hours=6` | metric history with expected ranges |
| GET | `/api/tables/{key}/runs` | recent check runs |
| POST | `/api/tables/{key}/run` | run the table's checks now |
| POST | `/api/tables/{key}/checks/{name}/accept-schema` | accept an intended schema change |
| GET | `/api/incidents?status=active` | incidents (open, acknowledged, resolved, active) |
| GET | `/api/incidents/{id}` | one incident with sample rows and timeline |
| POST | `/api/incidents/{id}/acknowledge` | acknowledge |
| POST | `/api/incidents/{id}/resolve` | resolve by hand |
| GET | `/api/config` | the YAML per table (connection passwords redacted) |

### CLI

```bash
python -m pipeline_doctor serve             # API + scheduler (+ dashboard if built)
python -m pipeline_doctor run-once          # run every check once and print the results
python -m pipeline_doctor validate-config   # check the YAML
python -m pipeline_doctor list-tables       # what is being monitored
```

### Adding a check type

One class and one test. The config loader, runner, incidents, API and dashboard pick it up without changes.

```python
from sqlalchemy import func, select
from pipeline_doctor.checks import register_check
from pipeline_doctor.checks.base import Check, CheckContext, CheckParams, CheckResult, Metric

class RowLimitParams(CheckParams):
    max_rows: int

@register_check
class RowLimitCheck(Check):
    type = "row_limit"
    Params = RowLimitParams

    def run(self, ctx: CheckContext) -> CheckResult:
        n = ctx.conn.execute(select(func.count()).select_from(ctx.table)).scalar_one()
        metric = Metric("rows", n, upper=self.params.max_rows)
        if n > self.params.max_rows:
            return CheckResult.fail(f"{n} rows > {self.params.max_rows}", metrics=[metric])
        return CheckResult.ok(f"{n} rows", metrics=[metric])
```

### Environment variables

| Variable | Default | Purpose |
|----------|---------|---------|
| `PD_DATABASE_URL` | SQLite file in the repo | metadata store |
| `SHOP_DATABASE_URL` | SQLite file in the repo | demo shop database (used by the YAML) |
| `PD_CONFIG_PATH` | `config/pipeline_doctor.yaml` | which config to load |
| `PD_SCHEDULER_ENABLED` | `true` | run checks on a schedule inside the API process |
| `DISCORD_WEBHOOK_URL`, `SLACK_WEBHOOK_URL` | empty | alert channels (alerts are off when empty) |
| `PD_DASHBOARD_URL` | `http://localhost:8080` | link used in alerts |
| `PD_ALERT_RATE_LIMIT_MAX` / `PD_ALERT_RATE_LIMIT_WINDOW_SECONDS` | `4` / `900` | alert rate limit per check per channel |
| `PD_SAMPLE_ROWS_LIMIT` | `10` | sample rows kept per incident |
| `PD_MASK_SENSITIVE` | `true` | mask `sensitive_columns` in samples |
| `GENERATOR_INTERVAL_SECONDS`, `BASE_ORDERS_PER_MINUTE`, `SEED_HOURS` | `60`, `40`, `3` | demo generator |

### Project layout

```
backend/pipeline_doctor/   service code: config, checks/, anomaly, runner, incidents, alerts, scheduler, api/
backend/tests/             pytest suite
demo/                      generator, chaos script, demo runner, volume backtest
frontend/                  React dashboard
config/                    YAML config
docker/                    Postgres init script
docs/screenshots/          images used in this README
PLAN.md                    milestones, check interface, metadata schema
INTERVIEW_NOTES.md         design decisions and Q&A
METRICS.md                 every measured number with its command and date
TECHNOLOGIES.txt           everything used, with versions
```

## What I would build next

- **History backfill** so the day-of-week baseline works on day one: compute past load sizes from the table itself instead of waiting three weeks.
- **Run checks in a worker pool** with a job queue (or a leader lock), so the API can scale to several replicas without running every check twice.
- **Retention and rollups** for metric history (raw points for 30 days, hourly after that).
- **Lineage-aware alerts**: when `orders` breaks, mark `daily_sales` as "affected upstream" instead of opening a separate incident for it.
- **Config editing in the dashboard**, with validation, and a "snooze" for known maintenance windows.
- **MySQL in CI** next to PostgreSQL, SQLite and DuckDB.
