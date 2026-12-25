# Validation record

The five changes build on 944413a. Local checks used Python 3.11, Node 24, system Chromium through Playwright and a disposable PostgreSQL 16 instance. CI targets Node 22.

| Check | Result |
| --- | --- |
| Backend pytest | 195 passed, one opt-in browser test skipped |
| Separate Chromium run with controlled responses | 1 passed, including mobile layout, saved annotations, follow-up and library editing |
| TypeScript and production build | Passed |
| Vitest | 4 passed |
| Ruff | Passed |
| Fixed citation fixtures | 16 of 16 passed |
| Mock benchmark | 25 topics, 325 task results |
| PostgreSQL smoke test | 100 history reads, 12 client threads, five pooled connections, zero checked out after completion |

On an empty local history with a cold pool, one run measured 3.65 ms median and 108.48 ms p95, including database connection setup. These values are environment-specific. They do not measure real research traffic.

The browser provider fixtures simulate a solar panel study. The live OAuth flow, external model quality, costs and hosted availability require separate evaluation. The question bank has no adjudicated results. See [operations](OPERATIONS.md) for reproduction instructions.
