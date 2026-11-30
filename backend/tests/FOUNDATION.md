# FND-010 — Foundation release checks

Use a disposable PostgreSQL **test database**, never the agency's production
DB. The database must already exist, and the test user must have CREATE schema
permission. Both pytest and the benchmark use temporary schemas. The benchmark
requires an explicit `AI_TRACKER_TEST_DATABASE_URL`, does not start the app,
and never sends provider requests. It drops only the schema it created (an
interrupted process may leave a schema named `fnd010_<random hex>`).

From `backend/`, with dependencies installed (`uv sync --frozen`):

```sh
export AI_TRACKER_TEST_DATABASE_URL='postgresql://USER:PASSWORD@localhost:5433/TEST_DB'
uv run pytest
uv run python -m tests.foundation_benchmark --projects 2 --measurements 3 --prompts 2 --models 2 --users 1 --iterations 2 > fnd010-smoke.json
uv run python -m tests.foundation_benchmark > fnd010-report.json
```

The full benchmark seeds 50 projects, 52 completed measurements per project,
20 prompts and 3 models (156,000 synthetic model outcomes, no Yandex rows).
It upgrades the old schema to head, compares fingerprints of original data,
backfills summaries twice (the second pass must do no work), compares sample
reports with and without summaries, and analyzes the synthetic tables. Two
alternating snapshot configurations exercise comparison across incompatible
measurements. The pytest migration test additionally verifies downgrade and
re-upgrade on a small fixture.

The report contains SQL plans (the FND-007 diagnostic queries), backfill time,
and median, p95 and maximum elapsed times of repository/service calls with five
concurrent reader threads after a warm-up. These are **not HTTP or browser
latencies**, and the workload has no concurrent writes or network/provider
calls. The report is synthetic and includes no agency data. Check CPU/disk
capacity before running it; no timing thresholds are asserted yet.

From `frontend/`, run the existing frontend checks:

```sh
npm ci
npm run check
npm run format:check
npm run lint
npx vitest run
npm run build
```

From the project root, `docker compose build backend frontend` checks image
builds without starting or migrating the live deployment. Do not start a
second copy of the live Compose project for testing.

Before FND-011, review the actual test outcomes, report and any failed checks.
