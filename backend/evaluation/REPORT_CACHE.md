# Report cache rollout

Keep the feature branch separate until Kyamuddin approves the merge. No deployments are required for local tests.

## Configuration

Both REPORT_CACHE_ENABLED and REPORT_CACHE_COALESCING default to false. For a local trial set both to true on the backend and restart it. Use the same settings and database on every worker. Schema initialization creates report_cache and report_cache_locks. Disabling reuse leaves existing user reports intact.

REPORT_CACHE_PUBLIC_QUESTIONS is a JSON object mapping operator-approved public prompts to TTL hours (1 to 2160). The default eight prompts are listed in app/config.py. Never include private data or time-relative questions. The list replaces the defaults. A missing prompt always bypasses sharing. Capitalization, meaningful punctuation, mode, scope and format matter. Whitespace and a final question mark are normalized. Bump REPORT_CACHE_VERSION on pipeline, source policy or payload changes. TTL edits change the key too.

Only new approved results with sufficient coverage and eligible evidence enter the cache. Existing user history is never imported. A hit creates a new private report with its own notes, chart and public evidence. Deleting history removes the user's copy. Public entries are independent and other users keep their copies. Fresh generation bypasses reads and is limited to three refreshes per minute per user in addition to the normal research limit. Use SHARED_STATE for database-backed limits across workers after evaluating its PDF retention implications.

## Operations

Inspect report_cache hits, accessed, generated, expires and flags. Flags count transitions into flagged status, not distinct reviewers. Investigate complaints and use app.report_cache.invalidate(cache_key) from a trusted backend process to quarantine a confirmed bad entry. Remove its prompt from the allowlist to block future reuse across versions. Existing copies are not recalled. Cache writes prune expired entries and evict least recently used entries above REPORT_CACHE_MAX_ENTRIES (default 5000). Reads reject expired entries even when idle. Expiration is not a scheduled physical deletion guarantee.

## Verification

Run python -m pytest tests/test_report_cache.py -q -s for SQLite checks and the 100-hit local microbenchmark. Run the full suite with RUN_BROWSER=1 and BROWSER_CHANNEL=chrome after building frontend for browser coverage. Use a separate staging database for PostgreSQL validation. Before production, verify two authenticated users, simultaneous requests across workers, crash recovery, cancellation, provider telemetry, snapshot privacy, real approval rate, cache hit rate, storage and latency under load. Do not infer provider billing savings from local fixture timings.
