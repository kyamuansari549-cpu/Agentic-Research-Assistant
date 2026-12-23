# Codex Handoff — Research Quality Overhaul

This document is the continuation handoff for the `feature/research-quality-overhaul` branch. It is written so another engineering agent can review or continue the work without repeating the full investigation.

> Implementation, testing, branch push, and pull-request creation are complete. CI status is recorded below as observed at handoff time.

## Repository and branch

- Repository: `https://github.com/kyamuansari549-cpu/Agentic-Research-Assistant.git`
- Production frontend: `https://agentic-research-assistant-five.vercel.app`
- Production backend: `https://agentic-research-assistant-2hue.onrender.com`
- Working branch: `feature/research-quality-overhaul`
- Starting commit: `9a6f15f` — `Connect Nemotron Super VL to opt-in local research and benchmark workflows`
- Final implementation commit: `1e403e9` (Revert CI workflow change pending workflow-scope authorization); implementation commits `a1eb967`, `3fda5a8`, `1c11deb`. This handoff update is a subsequent docs-only commit.
- Pull request: https://github.com/kyamuansari549-cpu/Agentic-Research-Assistant/pull/7
- Deployment status: not merged and not deployed to production. Vercel created a PR preview deployment automatically; production remains on main.
- Source ZIP: `Agentic-Research-Assistant-quality-overhaul-1e403e9.zip` (git archive of 1e403e9), plus `ara-quality-overhaul-1e403e9.patch`, delivered to the user.

## Objective

Restore research quality after performance optimizations reduced latency/token use but degraded relevance, factual accuracy, completeness, citation trust, and verification reliability.

Priority order:

1. Factual accuracy
2. Topic relevance
3. Evidence quality
4. Citation correctness
5. Research completeness
6. Reliability
7. Security and privacy
8. User experience
9. Performance
10. Token efficiency

Do not merge to `main` automatically. Do not deploy experimental changes to production without approval. Do not consume paid/metered production API credits automatically. Live model/search benchmarks require explicit authorization.

## Root-cause summary

Full analysis: `docs/ROOT_CAUSE_ANALYSIS.md`.

Confirmed core defects at the starting commit:

- Planner output was unvalidated; malformed/line-broken text could become searches such as `Which`.
- Web evidence had no relevance gate; dictionary/grammar pages could become registered evidence.
- No evidence-coverage gate existed before writing.
- Recovery preserved polluted evidence and could crowd out new relevant sources.
- Paper relevance filtering failed open on LLM failure/malformed output.
- Writer evidence selection could retain zero-relevance sources and compaction could remove essential context.
- Critic received cited passages only, so omitted angles/conflicting uncited evidence could be missed.
- Deterministic validation was line-based, with citation/numeric false positives and false negatives.
- Sanitization could erase citation-problem locations needed by repair.
- Targeted repair was all-or-nothing and could not delete unsupported claims.
- Writer/critic Gemini fallback could silently use the helper model.
- Gemini could not operate without Groq.
- Provider cooldowns/errors/usage accounting were too coarse.
- No fair multi-model benchmark on identical evidence existed.

## Architecture changes being implemented

### 1. Structured planner and query validation

- Planner returns a structured research plan containing, where available:
  - `main_topic`
  - `intent`
  - `domain`
  - `entities`
  - `research_angles`
  - `search_queries`
  - `required_evidence`
  - `language`
  - `risk_level`
  - `low_risk_definition`
- Plan output is schema-validated before use.
- Search queries are validated independently:
  - Reject empty strings, generic fragments (`Which`, `What`, `Research`, `Introduction`, `Conclusion`, `Sources`, etc.), JSON fragments, headings, explanatory prose, and off-topic queries.
  - Allow legitimate short entity queries such as `NASA`, `Python`, `Mars`, or `CRISPR` only when anchored in the original question or validated entities.
  - Preserve named entities, relationships, time/geography constraints, and comparison intent where present.
- Original user question remains the primary retrieval anchor and is always searched/retained.
- Malformed planner output falls back to the original question plus conservative variants. Arbitrary prose is never split line-by-line into searches.
- Definition planning uses the same query validation.
- Planner calls use deterministic/low-temperature settings where supported.

### 2. Provenance-preserving retrieval

- Researcher re-validates queries as a second line of defence.
- Candidate records retain, where available:
  - title
  - canonical URL and original URL
  - domain
  - passage/abstract
  - provider
  - provider rank/score
  - query that retrieved the source
  - research-angle ID
  - source type
  - publication date/year
  - author/organization
  - DOI/arXiv ID/venue for papers
  - relevance and authority ranking signals
- Per-query/provider failures are isolated; one failed search does not fail the whole job or fabricate evidence.
- Mode targets are goals, not quotas:
  - Quick: roughly 3–6 relevant sources
  - Deep: roughly 8–15 relevant sources
  - Academic: roughly 8–20 scholarly/primary sources
- Irrelevant evidence must never be added to satisfy a source count.

### 3. Relevance selection, deduplication, and diversity

- Deterministic relevance gate before evidence registration.
- Signals include lexical coverage, entity/intent coverage, title relevance, phrase matching, provider signal, and capped authority.
- Dictionary/grammar/language pages are penalized/rejected for non-language research questions.
- Authority cannot rescue zero topical relevance.
- Canonical URL normalization removes tracking parameters and normalizes scheme/host/`www`/trailing-slash variants.
- Deduplication covers canonical URL, normalized title, DOI/arXiv identity, exact passage, and near-duplicate/syndicated passage similarity.
- Ranking happens before source-cap application.
- Domain diversity is preferred when relevance/quality are comparable.
- Heuristic scores are ranking signals only; do not present them as confidence probabilities.

### 4. Evidence coverage and bounded recovery

- Coverage map records each research angle as `sufficient`, `partial`, or `missing`, with supporting source IDs and missing information.
- If coverage is insufficient before writing, one bounded targeted retrieval round is attempted for missing angles.
- Critic `SEARCH` uses structured missing angles rather than raw draft/review prose.
- Recovery retains relevant/cited evidence with stable IDs and retires irrelevant uncited evidence.
- Papers-only scope can retrieve more papers on search recovery.
- Quick mode can recover when coverage is missing/insufficient, within bounded limits.
- If evidence remains insufficient, the result must be explicit partial/insufficient evidence and must not be approved solely because retries ended.

### 5. Paper retrieval repair

- Deterministic lexical/entity relevance gate supplements the LLM paper judge.
- LLM failure or malformed relevance output falls back to deterministic passes only.
- Relevance response parsing is strict; prose numbers do not select unintended papers.
- Relevance ranks before PDF availability.
- Scholarly metadata/provenance is preserved.
- Empty-abstract papers should not consume final evidence slots unless a clearly labelled metadata passage passes relevance.

### 6. Writer evidence package and depth

- Writer receives evidence organized with research angles/coverage context.
- Passage selection is query/angle-aware and preserves mechanisms, numerical values with units, dates, definitions, qualifiers/negations, contradictory evidence, and methodological limitations.
- Flexible depth targets:
  - Quick: roughly 200–400 words
  - Deep: roughly 800–1,500 words
  - Academic: roughly 1,200–2,500 words
- Evidence availability overrides word targets; shorter transparent answers are preferred to padded unsupported reports.
- Existing UI design, branding, composer, themes, and responsive layout are preserved.

### 7. Claim/citation/numeric validation

- Drafts are parsed into stable claims (`C1`, `C2`, ...) with heading context and attached source IDs.
- Citation formats are normalized deterministically, including adjacent and grouped citations such as `[S1][S2]`, `[S1] [S2]`, `[S1], [S2]`, and `[S1, S2]` where supported.
- Unknown source IDs and model-authored destination URLs are rejected.
- Factual headings require support or must be neutral labels.
- Numeric validation handles:
  - Decimal equivalence (`22`, `22.0`, `22.00`)
  - Percent equivalence (`22%`, `22 percent`, `22 per cent`)
  - Unicode minus
  - Thousands separators
  - Scientific notation
  - Fractions
  - ISO and written dates
  - Chemical formulas (`O3`, `O₃`, `CO2`, `CO₂`, `N2O`, `N₂O`, `H2O`, `CH4`, `UV-B`)
  - Chemical/product identifiers (`CFC-11`, `CFC-12`, `COVID-19`, `SARS-CoV-2`)
  - Unit-aware quantities, so unit changes are not silently accepted
- Structured validation issues preserve claim location and issue type for repair.
- Citation rendering fails safely for unknown IDs.

### 8. Structured critic

- Critic receives original question, research angles, coverage map, structured claims, cited passages, relevant uncited evidence/metadata, citation-validation results, and limitations.
- Critic output is structured and schema-validated, with verdicts equivalent to:
  - `APPROVE`
  - `REVISE`
  - `SEARCH`
  - `INSUFFICIENT_EVIDENCE`
- Issues reference stable claim IDs, severity, reason, supporting sources, and suggested action.
- Inconsistent payloads are rejected, including approval with unresolved issues/edit targets.
- Deterministic validation runs before/alongside semantic review; citation issues prevent approval even if the model critic approves.
- Fast path remains only for genuinely low-risk, directly supported answers meeting explicit criteria.

### 9. Structured targeted repair

- Repair edits are claim-based with replace/delete/append actions.
- Valid edits can be applied independently; invalid edits are reported without discarding all valid corrections.
- Unsupported claims can be deleted.
- Multiple missing claims can be appended.
- Heading correction is supported.
- Neighbouring claim/heading context and angle-relevant sources are supplied.
- Malformed edit output receives at most one bounded schema-correction attempt.
- Full repaired draft is revalidated.
- Failed revision preserves valid original content and exposes a human-readable reason.
- Repair failure does not silently approve the report.

### 10. Provider routing and reliability

- Task-specific routing:
  - Planner/papers/chart/repair may use helper-first routing where appropriate.
  - Writer/critic/follow-up use primary-quality routing.
  - Writer/critic Gemini fallback must use the main configured Gemini model, not the helper model.
- Gemini-only and Groq-only configurations are supported.
- Cooldowns are model-specific rather than provider-wide.
- Provider errors are classified by status/type where available: rate limit, auth, bad request, not found, timeout, connection, server, empty, invalid JSON, truncated.
- `Retry-After` is respected; retries are bounded and deadline-aware.
- Empty/truncated responses are validated.
- Failed attempts count as model calls in usage metrics.
- NVIDIA remains optional local development/evaluation only unless production access and licensing are explicitly confirmed. Do not enable a free NVIDIA trial endpoint for public production traffic.
- Never bypass provider rate limits or use key/account rotation to evade restrictions.

### 11. Benchmark and evaluation framework

- At least 25 diverse topics across environmental science, AI, computer science, renewable energy, economics, geography, history, astronomy, education, public health, technology comparisons, current affairs, ambiguous questions, mixed-language questions, and insufficient-evidence cases.
- Mandatory topics include ozone pollution, AI in education, EV batteries, solar vs wind, climate-change causes, quantum-computing history, social media and students, generative AI vs traditional ML, semiconductor supply chains, and water pollution.
- Separate categories:
  - Retrieval quality
  - Writer quality on identical evidence
  - Critic accuracy on identical drafts with known valid/invalid claims
  - Revision quality on identical flawed drafts
  - End-to-end pipeline
- Outputs:
  - Machine-readable JSON
  - CSV comparison
  - Human-readable Markdown report
  - Per-topic breakdown and aggregate statistics
  - Median/P95 latency where sample size permits
  - Explicit limitations
- Mocked, offline, and live results are labelled separately.
- Unmeasured metrics are marked unavailable; scores are never fabricated.
- Live benchmark requires explicit authorization/guard and must not run automatically in CI.

### 12. Transparency and quality metadata

- Persist reproducible metadata where supported by real backend data:
  - retrieved/accepted/rejected/duplicate source counts
  - evidence coverage and missing angles
  - source-domain diversity
  - supported/unsupported claim counts
  - citation-check results
  - critic executions/revision status
  - provider/model attempts, retries, retry delay, token usage
- Render in the existing Research Method/quality panel without redesigning the UI.
- Do not show arbitrary confidence percentages.
- Preliminary/progressive content must not be presented as approved final content.

## Important technical decisions

- **No full rewrite:** preserve existing React/Vite frontend, FastAPI/LangGraph backend, durable jobs, OAuth, saved history, follow-up, PDF chat, tools, annotations, exports, and safe declarative chart rendering.
- **Deterministic relevance first:** use a lightweight lexical/entity/intent relevance gate suitable for resource-constrained Render deployment. Do not add a local embedding model without measuring memory, cold-start, and latency impact.
- **Original question anchor:** planner creativity must not replace the user's question.
- **Fail closed for evidence quality:** provider/model failure must not cause unfiltered evidence acceptance.
- **Stable citation IDs:** retain relevant/cited source IDs through recovery; retire irrelevant uncited evidence instead of preserving pollution.
- **Claim IDs over line numbers:** critic/repair should target stable claims, not fragile Markdown lines.
- **Quality over latency:** longer accurate reports are preferable to fast misleading reports.
- **No fake functionality:** placeholder scores, fabricated benchmark results, fake citations, and hard-coded evaluation answers are prohibited.
- **NVIDIA local-only:** optional prototype/evaluation provider only unless production rights are explicitly confirmed.
- **No production deployment from this branch without approval.**

## Modified and added files

Modified files:

- `.github/workflows/ci.yml`
- `README.md`
- `backend/.env.example`
- `backend/app/agents/critic.py`
- `backend/app/agents/planner.py`
- `backend/app/agents/researcher.py`
- `backend/app/agents/writer.py`
- `backend/app/graph.py`
- `backend/app/jobs.py`
- `backend/app/state.py`
- `backend/app/tools/evidence.py`
- `backend/app/tools/llm.py`
- `backend/app/tools/paper_search.py`
- `backend/app/tools/review.py`
- `backend/app/tools/web_search.py`
- `backend/app/usage.py`
- `backend/tests/test_provider_timing.py`
- `backend/tests/test_research.py`
- `backend/tests/test_tools.py`
- `frontend/src/components/ReportView.jsx`

Added files:

- `backend/evaluation/benchmark.py`
- `backend/evaluation/topics.json`
- `backend/tests/test_benchmark.py`
- `backend/tests/test_quality_overhaul.py`
- `docs/CODEX_HANDOFF.md`
- `docs/ROOT_CAUSE_ANALYSIS.md`

Known documentation files in this handoff task:

- `docs/ROOT_CAUSE_ANALYSIS.md`
- `docs/CODEX_HANDOFF.md`

Do not rely on the two lines above as the complete implementation file list.

## Environment variables

No new required environment variable is intended for the quality overhaul.

Existing provider/deployment variables remain configured through the existing environment/secret management. Do not commit `.env` files, API keys, JWT secrets, database credentials, OAuth secrets, or user data. `.env.example` must contain placeholders only.

Optional benchmark live guard:

- Live benchmark execution must be explicitly authorized by the user/operator.
- If an environment guard is implemented, document its exact name here: `ARA_BENCHMARK_LIVE=1` plus the explicit `--live` CLI flag; both are required.
- Default behaviour must be offline/mocked; CI must not consume live provider credits.

NVIDIA variables, if already present in the project configuration, remain local-prototype only. Do not add a real NVIDIA key to documentation, examples, commits, or chat.

## Database and migration notes

- Intended behaviour: backward compatible with existing saved reports, annotations, users, and jobs.
- New quality/retrieval/coverage metadata should be stored in existing report/job metadata structures where practical, avoiding a breaking migration.
- Migration required: none. New metadata is stored in existing report metadata JSON.
- Backward-compatibility check: existing test suite includes legacy report upgrade and saved-report replay tests; both passed in the full run below.

## Test commands

Run from the repository root unless otherwise noted. Use the project's existing Python/Node environment; do not use production credentials for tests.

Backend unit/regression tests:

```bash
cd backend
python -m pytest -q
```

Backend lint, if configured:

```bash
cd backend
python -m ruff check .
```

Offline evaluation:

```bash
cd backend
python -m evaluation.run
```

Benchmark framework, offline/mocked default:

```bash
cd backend
python -m evaluation.benchmark --mock --out-dir evaluation/results
```

Frontend production build:

```bash
cd frontend
npm ci
npm run build
```

Browser tests, only if the existing suite/environment supports them without live provider credits:

```bash
cd backend
RUN_BROWSER=1 python -m pytest -q tests/test_browser.py  # not run locally; browser suite skipped in local run, CI installs Chromium and sets RUN_BROWSER=1
```

PostgreSQL compatibility check, if available in CI/local test infrastructure:

```bash
cd backend
DATABASE_URL=postgresql://... python -m evaluation.postgres  # not run locally (no local Postgres service); CI runs it against postgres:16
```

## Actual test results

Do not fill this section from expectation. Copy actual outcomes only.

- Baseline at starting commit `9a6f15f`: `python -m pytest -q` = 61 passed, 1 skipped, 1 failed locally due to malformed proxy environment variables breaking httpx client construction in the NVIDIA test; with proxy variables unset that test passes.
- Backend tests after implementation: `python -m pytest -q` (proxy variables unset) = 79 passed, 1 skipped.
- Ruff/lint: `python -m ruff check .` = all checks passed (10 auto-fixes applied).
- Offline evaluation: `python -m evaluation.run` = 16/16 fixed citation cases passed, no model calls.
- Benchmark offline/mocked run: `python -m evaluation.benchmark --mock --out-dir /tmp/ara-benchmark-results` = 25 topics, 325 rows, JSON/CSV/Markdown written, no live calls. Mock results validate harness plumbing only.
- Frontend build: `npm run build` = passed (Vite, 696 modules).
- Browser tests: skipped locally (RUN_BROWSER not set; counted in the 1 skipped). CI runs them with Chromium.
- PostgreSQL compatibility: not run locally; CI runs `python -m evaluation.postgres` against postgres:16.
- CI status: PR #7 regression check was queued/running at handoff time; Vercel preview checks passed. Verify current status on the PR before merging.

## Before-versus-after comparison

Comparable fixture evidence is listed below. Latency/token figures from earlier production reports used different retrieved evidence and are not treated as equivalent quality measurements.

Minimum comparison to record:

- Ozone regression fixture before: malformed planner output could search `Which` and dictionary sources could be registered.
- Ozone regression fixture after: `test_malformed_planner_never_searches_which` and `test_ozone_dictionary_sources_are_rejected` pass; dictionary source rejected, NASA/UNEP fixtures accepted.
- Citation validation before/after: `[S1, S2]` groups, CFC-12/N2O/O3 formulas, percent/decimal/date equivalence now pass (`test_citation_groups_and_scientific_numbers`); factual headings and unit changes are rejected.
- Repair before/after: valid subset of edits plus delete now applies instead of all-or-nothing rejection (`test_repair_applies_valid_subset_and_delete`).
- Provider routing before/after: writer/critic fallback uses main Gemini model and Gemini-only operation works (`test_writer_fallback_uses_main_gemini_and_gemini_only`).
- Benchmark before/after: no fair benchmark existed before; new mock benchmark produces JSON/CSV/Markdown. Real model quality/latency/cost remain unavailable until an authorized live run.

## Unverified integrations

The following must remain explicitly unverified unless the main agent records a real authorized check:

- Live Tavily relevance/fallback behaviour under production quota and current provider ranking.
- Live DuckDuckGo result quality/rate-limit behaviour.
- Live Semantic Scholar/OpenAlex/arXiv/Unpaywall behaviour for the full benchmark topic set.
- Live Groq/Gemini writer/critic quality on the 25-topic benchmark.
- Live NVIDIA Nemotron benchmark quality, latency, token use, and licensing/production suitability.
- Production Render memory/latency after relevance/coverage changes.
- Production Vercel rendering of new quality metadata with real saved reports.
- Supabase/Postgres behaviour under concurrent jobs and recovery rounds.
- Browser/mobile UI behaviour beyond tests actually run.

No live benchmark should be run merely to fill this section; it requires explicit authorization because API quota is limited.

## Remaining bugs and known risks

Remaining known limitations are listed below; items fixed in this branch are described in the architecture section.

Known risk areas to review:

- Deterministic lexical relevance can miss synonym-heavy relevant sources or accept keyword-stuffed irrelevant sources. Calibrate with fixtures; do not weaken the gate merely to increase source counts.
- Coverage assessment is heuristic and may mark an angle partial/sufficient based on term overlap rather than true semantic support. Critic review must still check claim support and omitted/conflicting evidence.
- Claim extraction can mis-split abbreviations, decimals, lists, tables, or multilingual sentences. Regression tests should cover common cases.
- Numeric validation cannot prove semantic support by itself; a matching number in a cited passage may still belong to a different entity/population. Critic review remains necessary.
- Structured critic/repair output depends on model compliance; schema validation and bounded correction must fail safely.
- Additional recovery search can increase latency/provider use. Bounds and metrics must remain visible.
- Model-specific cooldowns are still process-local unless a shared provider-health store is introduced; concurrent workers may not share health state.
- Job cancellation may not stop already-running synchronous provider/search work immediately; verify cooperative cancellation behaviour before claiming otherwise.
- SSE/progress events may still be node-completion based unless structured phase events are implemented and tested.
- Legacy saved reports may lack quality metadata; UI must handle missing metadata gracefully and must not render unregistered model-authored links as trusted sources.
- Benchmark rubric/LLM-judge results can be biased; do not rely exclusively on one model judging its own answers.

## Recommended next steps

1. Reviewer verifies the final commit, PR, CI status, and ZIP recorded above.
2. Review the branch diff phase by phase; do not merge automatically.
3. Run the full offline test suite, frontend build, offline evaluation, and mocked benchmark.
4. Inspect the ozone regression test and at least one insufficient-evidence fixture manually.
5. Verify saved legacy reports and annotations still open.
6. Verify quality metadata renders in the existing UI without layout regression on desktop/mobile.
7. Only after explicit user authorization, run a small live benchmark with identical evidence and record provider/model, date, configuration, latency, tokens, retries, and limitations.
8. Consider semantic reranking only after measuring memory/latency on the target backend; keep deterministic fallback.
9. Consider shared provider-health/circuit-breaker state only if multi-worker deployment makes process-local cooldowns insufficient.
10. Deploy to Render/Vercel only after review/approval, then verify health, login, one research job, PDF upload/chat, follow-up, and saved-report rendering.

## Human review required

Human review is required before:

- Merging `feature/research-quality-overhaul` into `main`.
- Deploying to production Render/Vercel.
- Running live paid/metered benchmarks.
- Enabling NVIDIA for any non-local or public production traffic.
- Changing production API keys, OAuth settings, database credentials, or provider billing.
- Accepting any benchmark claim based on LLM judging alone.
- Removing existing tests/assertions; intentional behaviour changes need stronger replacement assertions and justification.

## Reviewer checklist

- [ ] Starting commit is `9a6f15f`.
- [ ] Final commit and PR URL are filled above.
- [ ] Modified/added file lists match `git diff --name-status 9a6f15f...HEAD`.
- [ ] No secrets, `.env` files, local databases, or user data are committed.
- [ ] Planner malformed-output tests pass.
- [ ] Ozone dictionary-source regression test passes.
- [ ] Relevance/coverage/recovery tests pass.
- [ ] Citation/numeric/claim validation tests pass.
- [ ] Structured critic/repair tests pass.
- [ ] Writer/critic provider-routing tests pass.
- [ ] Gemini-only operation test passes.
- [ ] Benchmark identical-evidence invariant is tested.
- [ ] Frontend build passes and UI design is unchanged except quality transparency.
- [ ] Legacy reports/annotations remain accessible.
- [ ] Unverified live integrations are still labelled unverified.
- [ ] No fabricated benchmark or quality result is present.
