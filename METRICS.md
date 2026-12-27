# Metrics

Every number here was measured, with the exact command and the date. Anything not measured yet is listed under "Not measured yet" and has no number.

Environment for all measurements below: Windows 11, Python 3.13.2, Node 22.17, run locally. Docker was not installed on this machine, so nothing below ran in Docker or on PostgreSQL.

## Tests

Date: 2026-12-22

| What | Command | Result |
|---|---|---|
| Backend tests (SQLite metadata store; checks on SQLite and DuckDB) | `PD_TEST_DB=sqlite python -m pytest -q` | 141 passed |
| Lint | `ruff check .` | All checks passed |
| Frontend tests | `cd frontend && npx vitest run` | 12 passed (3 files) |
| Frontend production build | `cd frontend && npx vite build` | built, largest chunk 447.84 kB (charts) |
| Config validation | `python -m pipeline_doctor validate-config` | 1 datasource, 3 tables, 17 checks |

The PostgreSQL variants of the tests (`PD_TEST_DB=postgres`, which uses testcontainers) need Docker and were not run locally.

## Scope of the demo setup

Date: 2026-12-22. Command: `python -m pipeline_doctor list-tables`

- 3 monitored tables (`shop.orders`, `shop.customers`, `shop.daily_sales`)
- 17 checks in total, plus the built-in `table_available` check on each table

## Volume methods compared (backtest)

Date: 2026-12-22. Command: `python -m demo.backtest_volume --seeds 7 1 2 3`

Setup: 8 weeks of simulated hourly loads per seed, using the same daily and weekly pattern as the demo generator. The first 4 weeks are warm-up and the last 28 days are scored. 12 real failures are injected in the scored period: loads that drop to 10% of normal. A false alert is a normal hour the method flagged. A false incident counts back-to-back flagged hours once, the same way repeat failures attach to one incident.

| Seed | Method | False alerts per day | False incidents per day | Injected failures caught |
|---|---|---|---|---|
| 7 | fixed | 6.79 | 1.21 | 12/12 |
| 7 | zscore | 7.54 | 0.96 | 12/12 |
| 7 | day_of_week | 0.0 | 0.0 | 12/12 |
| 1 | fixed | 6.93 | 1.36 | 12/12 |
| 1 | zscore | 12.39 | 1.14 | 4/12 |
| 1 | day_of_week | 0.0 | 0.0 | 12/12 |
| 2 | fixed | 6.86 | 1.21 | 12/12 |
| 2 | zscore | 7.29 | 0.96 | 11/12 |
| 2 | day_of_week | 0.04 | 0.04 | 12/12 |
| 3 | fixed | 6.86 | 1.32 | 12/12 |
| 3 | zscore | 16.29 | 1.36 | 1/12 |
| 3 | day_of_week | 0.04 | 0.04 | 12/12 |

The fixed method used these limits: seed 7: 1140 to 4560 rows per hour, seed 1: 1150 to 4598, seed 2: 1153 to 4613, seed 3: 1126 to 4503.

### Day-of-week minimum spread: sensitivity

Date: 2026-12-22. Commands: `python -m demo.backtest_volume --seeds 7 1 2 3 --min-relative-spread 0.05`, the same with `0.08`, and the default (`0.10`) above.

| `min_relative_spread` | False alerts per day (seeds 7, 1, 2, 3) | False incidents per day (seeds 7, 1, 2, 3) | Caught |
|---|---|---|---|
| 0.05 | 1.68, 0.57, 0.93, 1.79 | 0.71, 0.54, 0.54, 1.04 | 12/12 on every seed |
| 0.08 | 0.04, 0.0, 0.11, 0.11 | 0.04, 0.0, 0.11, 0.11 | 12/12 on every seed |
| 0.10 (default) | 0.0, 0.0, 0.04, 0.04 | 0.0, 0.0, 0.04, 0.04 | 12/12 on every seed |

These numbers come from simulated data. They show how the methods compare on a seasonal pattern. They are not a promise about a real pipeline.

## Live chaos demo: time to detect each failure

Date: 2026-12-22, run started 08:02 UTC. Results file: `demo/results/demo_run_20261222T080231Z.json` (kept locally, not committed).

Setup: the order generator (`python -m demo.generator`, one load every 60 s) and the API (`python -m pipeline_doctor serve --port 8001`) ran locally with fresh SQLite files for both the shop database and the metadata store. Checks on `shop.orders` run every 30 s. Then:

```
SHOP_DATABASE_URL=sqlite:///<run folder>/shop.db python -m demo.run_demo --api http://localhost:8001
```

Detection time runs from the moment the chaos command was applied to the incident's own `opened_at`. Resolve time runs from the undo to the incident's `resolved_at`. The script never triggers a check run itself, and nobody used the dashboard during the run (the API log shows no POST requests).

| Failure injected | Check that caught it | Detection time (s) | Time to resolve after undo (s) |
|---|---|---|---|
| stall | freshness | 114.0 | 59.2 |
| drop-column | schema | 29.7 | 29.4 |
| rename-column | schema | 29.0 | 29.7 |
| null-flood | completeness | 59.4 | 29.0 |
| duplicate-burst | uniqueness | 29.7 | 29.4 |
| volume-crash | volume | 29.1 | 59.9 |
| bad-category | category_values | 59.4 | 29.9 |

- Caught 7 of 7 failure types. The slowest detection was 114.0 s, for the stall: the freshness limit is 2 minutes, so it has to wait for the data to get old.
- The run opened 7 incidents, one per failure, each on the check it was aimed at. No other incident was opened, and all 7 were resolved automatically by the next passing check.
- The volume crash was caught by the z-score fallback, because the day-of-week baseline needs 3 weeks of history and this run was minutes old.

### Earlier runs that are not used above

- The first run on 2026-12-22 was thrown out because the dashboard was used during it (2 manual "Run checks now" clicks and a manual resolve showed up in the API log), which made the stall timing wrong. That run also showed one false volume alert: a normal load of 21 rows scored z = -3.4. After that, the volume z-score never assumes a spread below the square root of the average count (see INTERVIEW_NOTES.md, decision 9b).
- A second clean run on 2026-12-22, started 07:44 UTC, caught 7 of 7 with similar times (slowest 114.7 s). It also opened one extra warning incident on `amount_distribution` during the stall test (the amount mean was 4.8 standard deviations below recent runs). The distribution check then got a minimum spread of 5% of the mean (decision 12b). The run above is the first one after that change.

## Not measured yet

- The test suite on PostgreSQL (needs Docker)
- `docker compose up` start-up time and the demo running inside Docker
- A CI run on GitHub Actions
- Anything on MySQL
- Check run time on large tables (the demo tables are small)
