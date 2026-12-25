# Running and evaluating the research assistant

## Local containers

Use Docker Compose 2.24 or later. Follow the README for provider and OAuth settings in backend/.env. The sample reader and health check work without provider credentials. Set a stable JWT_SECRET to preserve sign-in across restarts.

From the repository root, generate a password once and keep it in a password manager. Reuse it for the same database volume.

```sh
export POSTGRES_PASSWORD="$(openssl rand -hex 24)"
docker compose up --build -d --wait
curl --fail http://localhost:8000/api/health
```

Open http://localhost:5173. Only loopback ports are published. The browser API URL is compiled into the web build. For hosting, configure VITE_API_BASE as a frontend build argument, use HTTPS, set origin and callback URLs, and supply credentials through a secret manager. Compose defaults are for one local installation.

Run `docker compose down` to stop services while keeping the database. Back up PostgreSQL with pg_dump before upgrades and rehearse restoring to a separate database. Never reuse the local test password in production.

## Database and jobs

Application startup upgrades the schema through Alembic. Run `python -m app.db` from backend to upgrade before starting workers. Revision 001 adopts existing SQLite and PostgreSQL databases and adds decimal reservation storage. Revision 002 adds editable library fields. The baseline has no destructive downgrade. Restore a backup for rollback. Stop old workers before migrating. A pre-upgrade job has no historical reservation ledger.

DB_POOL_SIZE defaults to five connections per process, with no overflow. Reserve capacity for migrations and administration. Each SSE client polls every 0.5 to 3 seconds. The worker lease guards progress saves. Reclaiming a job restarts the graph and retains its dollar reservations. Token estimates and step timings still cover the latest attempt only. Stop prevents future tracked requests once cancellation commits. Already-dispatched calls can still finish and incur charges.

MAX_RUN_USD needs REQUEST_CEILING_USD for every enabled tracked provider. Set conservative prices and vendor billing limits. Follow-ups, including the additional verification call, are separately rate limited and outside this per-research budget. Shared PDF storage is opt-in. Review retention requirements before enabling SHARED_STATE.

## Local verification

Run in frontend with Node 22.

```sh
npm ci
npm run typecheck
npm test
npm run build
```

Run in backend with Python 3.11 and requirements-dev.txt installed.

```sh
python -m ruff check .
python -m pytest -q
python -m playwright install chromium
RUN_BROWSER=1 python -m pytest -q tests/test_browser.py
python -m evaluation.run
python -m evaluation.benchmark --mock --out-dir evaluation/results
python -m evaluation.dashboard evaluation/results/benchmark.json
python -m evaluation.field_study > evaluation/results/questions.json
```

Stop the local Compose stack before the browser test because it uses ports 5173 and 8000. The HTML dashboard is self-contained. CI archives it with the mock inputs and outcomes. The history smoke test runs 100 read-only requests across 12 threads using an existing local PostgreSQL schema. Run `python -m evaluation.history_load` with DATABASE_URL configured. It measures a small database workload and does not simulate research traffic.

## Live quality evaluation

The 100 generated questions cover 20 subjects and five question types. They have no human labels. Keep them separate from development examples. Freeze a model version, price schedule, research mode and code revision. Run questions with explicit provider budget approval. Record failures too. Have two reviewers independently compare claims to original sources and adjudicate disagreements before scoring. Record one row per question in a JSON array. Use null for unknown costs, times or material errors.

```json
[{"id":"T01Q1","completed":true,"approved":false,"material_error":null,
  "supported":3,"unsupported":1,"uncertain":2,"seconds":12,"usd":null}]
```

This is a synthetic format example. Run `python -m evaluation.field_study --reviews reviews.json` to see the denominators, claim support, incorrect approvals, p95 latency and mean known cost. Uncertain claims are counted separately. Incorrect approval rate uses reviewed approvals as its denominator.

For fixed-evidence provider comparisons, see evaluation/benchmark.py for the required case schema and explicit live opt-in. Pass its live.json to evaluation.dashboard. Keep raw answers private. No accuracy conclusions follow from mock success.
