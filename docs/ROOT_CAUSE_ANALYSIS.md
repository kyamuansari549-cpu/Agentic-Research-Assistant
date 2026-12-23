# Root Cause Analysis — Research Quality Regression

- Repository: `kyamuansari549-cpu/Agentic-Research-Assistant`
- Branch: `feature/research-quality-overhaul`
- Starting commit: `9a6f15f` (`Connect Nemotron Super VL to opt-in local research and benchmark workflows`)
- Scope of this document: audit findings and the repair plan being implemented on this branch.
- Evidence rule: findings below are from code inspection and controlled offline reproduction of parser/validator behaviour. No live provider API was used to establish them, and no benchmark result is claimed here.

## Executive conclusion

The reported failure — a research question such as “How pollution is affecting ozone layer” producing English-dictionary/grammar sources and a conclusion that the question could not be answered — is explainable by compounding defects rather than by one provider outage:

1. Planner output was not validated, so malformed or line-broken model text could become standalone searches such as `Which`.
2. Retrieved web records had no relevance gate, so any public URL with a non-empty snippet could become evidence.
3. There was no evidence-coverage gate before writing, so irrelevant evidence proceeded to the writer and could be preserved through recovery.
4. Review and repair were too fragile to reliably rescue the report: the critic saw cited passages only, deterministic validation was line-based, and targeted repair was all-or-nothing.
5. Provider routing could silently downgrade writer/critic fallback to a helper model, and Gemini could not run unless Groq was configured.
6. There was no fair benchmark comparing models on identical evidence, so speed/token improvements could be mistaken for quality improvements.

The exact production planner response for the reported job is not stored in the repository, so the precise malformed output cannot be proved from code alone. The parser demonstrably permits the failure mode, and the missing relevance/coverage gates demonstrably allow its result to reach the final report.

## Symptom and reproduction logic

Reported sources included dictionary/grammar pages for the word “which”. The code-supported path is:

1. The planner returns line-broken or otherwise malformed text equivalent to:

   ```text
   Which
   pollutants
   affect the ozone layer?
   ```

   or a one-item plan whose first extracted fragment is `Which`.

2. The old planner parser treats each non-empty line as an independent search.
3. The researcher searches `Which` literally.
4. A web provider returns dictionary, grammar, and “which in a sentence” pages.
5. Evidence collection accepts them because they have public URLs and text.
6. No relevance or coverage check rejects them.
7. The writer receives evidence that cannot answer the ozone question.
8. The final report presents irrelevant sources and/or an insufficient-evidence conclusion.

Controlled offline checks of the old parser logic showed transformations equivalent to:

```text
"Which\npollutants\naffect the ozone layer?"
→ ["Which", "pollutants", "affect the ozone layer?"]

'{"queries":["Which pollutants affect ozone?"]}'
→ ['{"queries":["Which pollutants affect ozone?"]}']

'["Which", {"query":"pollution ozone"}, null, ""]'
→ ["Which", "{'query': 'pollution ozone'}", "None"]

"[]"
→ ["[]"]
```

These are parser-behaviour reproductions, not claims about the exact production response.

## Confirmed defects

### RCA-1 — Planner output was unvalidated

- Severity: Critical
- Area: planner/query generation
- Evidence:
  - The planner asked for sub-questions rather than a structured research plan.
  - A JSON list was accepted without requiring every item to be a meaningful topical string.
  - Non-string items could be stringified into searches.
  - If JSON parsing failed, every non-empty line became a search.
  - Headings, explanations, JSON fragments, empty results, and individual question words were not rejected.
  - A JSON object containing `queries` was not handled consistently in the normal planner path.
  - The original user question was not retained as a mandatory retrieval anchor.
  - Definition-planner queries had the same validation gap; a query such as `which` could pass.

- Impact: one malformed planner response can redirect retrieval away from the user's topic.
- Correction being implemented:
  - Structured planner output validated with a strict schema.
  - Query validator rejecting generic fragments, JSON fragments, headings, empty strings, and off-topic queries.
  - Legitimate short entity queries such as `NASA`, `Mars`, or `CRISPR` allowed only when anchored in the original question or validated plan entities.
  - Original question always retained as the first retrieval anchor.
  - Malformed planner output falls back to the original question and conservative variants; arbitrary prose is never line-split into searches.
  - Same validation applied to definition planning.
- Regression tests required:
  - Malformed JSON, Markdown-fenced JSON, prose/headings, generic standalone queries, empty list, non-string list items, original-question anchoring, definition-query rejection, Hindi/Hinglish topical retention.

### RCA-2 — Researcher searched planner text verbatim and lost provenance

- Severity: Critical
- Area: researcher/retrieval
- Evidence:
  - Web queries were planner descriptions truncated to a fixed length.
  - There was no second query-validation defence in the researcher.
  - The original question was not guaranteed to be searched.
  - Results from all queries were flattened without retaining which query or angle retrieved each record.
  - Provider, rank, score, publication date, author/organization, domain, and retrieval context were discarded.
  - Mode did not meaningfully control accepted-evidence targets.
  - A web-search exception was not isolated per query in the same way paper search was.

- Impact: malformed planning propagates directly into retrieval, and later ranking/coverage/debugging cannot reconstruct why a source was selected.
- Correction being implemented:
  - Researcher re-validates queries and always anchors on the original question.
  - Each candidate retains query, angle, provider, rank/score where available, domain, source type, and publication metadata where available.
  - Per-query failures are isolated.
  - Mode-specific accepted-source targets are used as goals, never as quotas to fill with irrelevant evidence.
- Regression tests required:
  - `Which` is never sent as a standalone search for the ozone regression.
  - Provider/query provenance is preserved.
  - One provider/query failure does not fail the whole job.

### RCA-3 — Web evidence had no relevance gate

- Severity: Critical
- Area: web search/evidence selection
- Evidence:
  - If Tavily returned any normalized results, they were returned immediately even if all were irrelevant.
  - DuckDuckGo/Wikipedia fallback ran only when Tavily was absent, failed, or empty — not when Tavily results were off-topic.
  - Keyless fallback included Wikipedia, making word/entity pages likely for malformed queries.
  - Normalization discarded provider score/date/author/provenance.
  - Evidence collection checked only non-empty text, public-looking URL, exact URL duplication, and exact long-passage duplication.
  - It did not check topical relevance, entity/intent coverage, authority, dictionary/grammar content, canonical URL equivalence, tracking parameters, title duplication, near-duplication, DOI identity, or domain diversity.
  - Sources were accepted in arrival order and capped before ranking, so irrelevant early results could crowd out relevant later results.

- Impact: dictionary pages and other off-topic records can become registered evidence and appear in the final source list.
- Correction being implemented:
  - Deterministic relevance selection before evidence registration.
  - Lexical/entity/intent coverage, title relevance, phrase matching, provider signal, and capped authority signal.
  - Dictionary/grammar penalty for non-language research questions.
  - Authority cannot rescue zero topical relevance.
  - Canonical URL normalization, tracking-parameter removal, normalized-title deduplication, DOI/arXiv identity, exact and near-duplicate passage detection, and domain-diversity handling.
  - Ranking before applying the source cap.
  - DuckDuckGo research fallback no longer treats Wikipedia word pages as ordinary research evidence.
- Regression tests required:
  - Ozone dictionary/grammar rejection.
  - Authoritative-but-irrelevant rejection.
  - Relevant lower-authority source ranked above irrelevant authoritative source.
  - Canonical/tracking/title/near-duplicate deduplication.
  - Zero-overlap sources do not fill quotas.
  - Dictionary evidence remains possible for an explicit word-definition question.

### RCA-4 — No evidence-coverage analysis before writing

- Severity: Critical
- Area: graph/researcher/writer handoff
- Evidence:
  - The graph moved planner → researcher → coder → writer → critic without a coverage state.
  - There was no per-angle supporting-source map, missing-angle list, accepted/rejected metrics, or search-round state.
  - The writer was asked to synthesize whatever the researcher collected.
  - Critic-triggered search was late and generic.

- Impact: a report can be drafted from evidence that does not answer the question, instead of triggering targeted retrieval or an explicit insufficient-evidence state.
- Correction being implemented:
  - Evidence coverage map by research angle: `sufficient`, `partial`, or `missing`.
  - One bounded targeted recovery round before writing when coverage is insufficient.
  - Missing angles are passed as structured state rather than raw critic prose.
  - If evidence remains insufficient, only relevant sources are retained and the report must not be marked approved merely because retries ended.
- Regression tests required:
  - Missing angle triggers exactly one bounded targeted search.
  - Recovery query contains original entities/missing angle, not draft/review prose.
  - Insufficient evidence after recovery is not padded with irrelevant sources and is not approved.

### RCA-5 — Recovery preserved polluted evidence

- Severity: High
- Area: revision search/evidence registry
- Evidence:
  - Critic `SEARCH` searched only the original question once.
  - Existing evidence was placed first to preserve citation IDs.
  - New results were appended after old evidence and subjected to the same arrival-order cap.
  - Irrelevant sources remained registered and visible.
  - Papers-only scope did not route critic search back to paper retrieval.
  - Quick mode had no recovery path.

- Impact: even when recovery found relevant evidence, the writer and UI could still be polluted by the original irrelevant registry.
- Correction being implemented:
  - Retain relevant/cited evidence with stable IDs; retire irrelevant uncited evidence.
  - Append newly accepted recovery evidence without letting old evidence crowd it out by arrival order.
  - Bounded targeted search for web and papers scopes, including a coverage-driven quick-mode recovery where appropriate.
- Regression tests required:
  - Previously cited relevant IDs remain stable.
  - Irrelevant uncited evidence is removed during recovery.
  - Papers-only search retrieves more papers.
  - New relevant sources are not crowded out by old evidence.

### RCA-6 — Paper relevance filtering failed open

- Severity: High
- Area: academic retrieval
- Evidence:
  - The paper relevance prompt was inclusive: “when in doubt, keep it.”
  - If the LLM call failed or returned no usable numbers, the first papers were returned unfiltered.
  - Response parsing extracted every integer anywhere in the response.
  - A response containing `NONE` anywhere could discard all papers even if it also selected some.
  - Papers were sorted by PDF availability before relevance was established.
  - OpenAlex was consulted only when Semantic Scholar returned nothing, not when its results were irrelevant.
  - DOI/venue/citation/provider/query provenance could be discarded during evidence collection.

- Impact: wrong-topic academic sources can enter evidence, while relevant papers can be ranked below weaker open-access records.
- Correction being implemented:
  - Deterministic lexical/entity relevance gate before/after the LLM judge.
  - Strict relevance-response parsing.
  - Failure falls back to deterministic passes only, never to unfiltered first-N papers.
  - Relevance ranks before PDF availability; PDF access is only a tie-breaker.
  - Provenance and scholarly metadata are preserved.
- Regression tests required:
  - LLM failure/malformed response keeps only deterministic passes.
  - Exact `NONE` returns no papers; prose numbers do not select unintended papers.
  - Relevant paper without PDF ranks above irrelevant paper with PDF.
  - DOI/title variants deduplicate.

### RCA-7 — Writer evidence selection could retain zero-relevance sources

- Severity: High
- Area: writer evidence package
- Evidence:
  - Repair-source selection used simple word overlap, included stopwords, ignored short technical terms, and had no minimum threshold.
  - It filled requested slots even when overlap was zero.
  - Writer compaction could select a sentence window by overlap and discard mechanisms, qualifiers, dates, units, conflicts, or limitations outside that window.
  - Academic mode could send every collected passage, including irrelevant ones.

- Impact: irrelevant evidence can re-enter repair prompts, and relevant context can be removed in the name of token reduction.
- Correction being implemented:
  - Minimum relevance threshold for repair-source filling.
  - Short technical terms and chemical formulas retained in tokenization.
  - Query/angle-aware passage selection preserving numbers, units, negations, qualifiers, mechanisms, conflicts, and limitations.
  - Mode-specific depth guidance without forcing padding when evidence is insufficient.
- Regression tests required:
  - Zero-overlap sources do not fill repair slots.
  - Writer block preserves qualifier/mechanism/number-unit context.
  - Deep/academic guidance is present without fabricating depth.

### RCA-8 — Critic saw cited passages only

- Severity: High
- Area: critic/review
- Evidence:
  - The critic received the original question, numbered draft, and only passages whose IDs were cited.
  - It did not receive research angles, coverage results, required evidence, uncited relevant passages, or source authority metadata.
  - A writer could cite one relevant source, omit a required angle, or ignore conflicting uncited evidence and still be approved.

- Impact: false approval risk, especially for deep and academic reports.
- Correction being implemented:
  - Structured critic input includes original question, research angles, coverage map, structured claims, cited passages, and relevant uncited evidence/metadata.
  - Approval requires both claim support and sufficient angle coverage.
  - Structured critic output is schema-validated; inconsistent approval payloads are rejected.
- Regression tests required:
  - Critic receives angles/coverage and uncited conflict context.
  - `APPROVE` with issues/edit targets does not approve.
  - Malformed critic output does not approve.
  - Citation issues prevent approval even if the critic approves.

### RCA-9 — Deterministic validation was line-based, not claim-based

- Severity: High
- Area: citation/numeric validation
- Evidence:
  - Each non-heading line needed a citation; sentences/claims within a line were not separated.
  - A citation anywhere on a line was treated as supporting every assertion and number on that line.
  - Factual headings were exempt from citation/numeric checks.
  - Citation groups such as `[S1, S2]` were not normalized consistently.
  - Numeric validation compared raw number strings anywhere in cited source blocks.
  - False positives included identifiers such as `CFC-11`, `COVID-19`, and `SARS-CoV-2`; percent wording, decimal trailing zeros, Unicode minus, scientific notation, fractions, and date formats were handled poorly.
  - False negatives included unit changes such as `5 miles` → `5 km`, and numbers matching unrelated source text.

- Impact: valid reports can be rejected for formatting, while unsupported claims can pass deterministic checks.
- Correction being implemented:
  - Claim extraction with stable claim IDs and heading context.
  - Citation-group normalization.
  - Factual-heading validation.
  - Numeric normalization for Decimal equivalence, percent wording, Unicode minus, thousands separators, scientific notation, fractions, ISO/written dates, chemical formulas, and product/chemical identifiers.
  - Unit-aware quantity checks.
  - Safe citation rendering for unknown IDs.
- Regression tests required:
  - Combined citation groups, wrapped paragraphs, factual headings, duplicate claims.
  - Chemical formulas and identifiers do not trigger numeric mismatch.
  - Percent/decimal/date/scientific-notation equivalence.
  - Unit change and unsupported statistics still fail.

### RCA-10 — Sanitization could erase the location of a citation problem

- Severity: High
- Area: validation/repair handoff
- Evidence:
  - Draft checking recorded an issue but returned a sanitized draft.
  - Repair tried to rediscover failing lines from sanitized text.
  - A custom link or unknown citation beside a valid citation could disappear during sanitization, leaving repair with “No editable line was identified.”

- Impact: known citation problems could become unrepairable and terminate review.
- Correction being implemented:
  - Structured validation issues carry claim/line identity and issue type.
  - Repair uses recorded locations instead of rediscovering them only from sanitized text.
- Regression tests required:
  - Custom-link issue preserves claim location.
  - Unknown citation beside valid citation preserves claim location.

### RCA-11 — Targeted repair was all-or-nothing

- Severity: High
- Area: writer repair
- Evidence:
  - Repair required exactly every allowed line and no others.
  - One valid correction out of several requested edits caused the whole repair to be rejected.
  - Unsupported claims could not be deleted.
  - Only one appended claim was supported.
  - Headings could not be repaired.
  - List-format edits, prose around JSON, trailing commas, and other common JSON defects were rejected without a bounded correction attempt.
  - Repair failure terminated review even when revision budget remained.

- Impact: reports showing “Kept the original draft because the edits failed validation” could retain known problems despite partially valid corrections being available.
- Correction being implemented:
  - Structured claim-based edits with replace/delete/append actions.
  - Valid edits applied independently; rejected edits reported with reasons.
  - Multiple appends and heading correction supported.
  - One bounded malformed-output correction attempt.
  - Recoverable repair failures distinguished from terminal failure after budget exhaustion.
  - Full repaired draft revalidated.
- Regression tests required:
  - Valid subset of edits applied.
  - Unsupported claim deletion, multiple appends, heading repair.
  - Malformed edit JSON correction attempt.
  - Unchanged repair triggers re-review rather than silent approval.
  - Repair failure uses remaining revision budget where appropriate.

### RCA-12 — Writer/critic fallback could silently use the helper model

- Severity: High
- Area: provider routing
- Evidence:
  - Helper-task routing reversed provider order for planner/papers/chart/repair, but Gemini model selection used the helper model for every non-default task.
  - Therefore, if Groq failed during writer or critic work, Gemini Flash-Lite/helper could write or verify the report instead of the configured main Gemini model.
  - Existing routing tests covered successful first attempts, not writer/critic fallback model choice.

- Impact: quality-critical writing and verification could be downgraded silently during provider failure.
- Correction being implemented:
  - Task-specific routing: planner/papers/chart/repair may use helper-first routing; writer/critic/follow-up use primary-quality routing.
  - Gemini fallback for writer/critic must use the main configured Gemini model, never the helper.
- Regression tests required:
  - Writer Groq failure falls back to main Gemini.
  - Critic Groq failure falls back to main Gemini.
  - Helper tasks still route as intended.

### RCA-13 — Gemini could not operate without Groq

- Severity: High
- Area: provider availability
- Evidence:
  - `call_llm()` raised before provider selection when the Groq client was absent, even if Gemini was configured.
  - Helper tasks and fallback therefore remained Groq-dependent.

- Impact: a valid Gemini-only configuration could not run research.
- Correction being implemented:
  - Provider selection supports Groq-only, Gemini-only, and Groq+Gemini configurations.
  - Missing-provider errors distinguish “no provider configured” from transient provider failure.
- Regression tests required:
  - Gemini-only helper and writer operation.
  - Groq-only operation remains intact.
  - No-provider configuration fails clearly without exposing secrets.

### RCA-14 — Provider cooldowns, errors, and usage accounting were too coarse

- Severity: Medium
- Area: provider reliability/observability
- Evidence:
  - Cooldowns were keyed by provider only, so a helper-model failure could block the main Gemini model and vice versa.
  - Gemini non-200 responses were broadly treated as transient, losing distinctions among 400/401/403/404/429/5xx.
  - Empty/truncated responses were not handled consistently.
  - Retry deadline controlled attempt start rather than completion.
  - Displayed model-call counts counted successful recorded calls, undercounting failed attempts.
  - Token budget was a pre-call soft check without output caps.

- Impact: avoidable delays, misleading metrics, and weaker diagnosis of provider failures.
- Correction being implemented:
  - Model-specific cooldown keys.
  - Error classification preserving HTTP status and `Retry-After` where available.
  - Empty/truncated response validation.
  - Deadline-aware attempt handling and bounded retries.
  - Failed attempts counted as model calls.
  - Task-specific output caps where supported.
- Regression tests required:
  - Helper cooldown does not block main Gemini and vice versa.
  - 400/401/403/404/429/500/503/timeout/connection/empty/truncated classification.
  - Retry-After handling, failed-attempt counting, and token-cap behaviour.

### RCA-15 — No fair multi-model benchmark existed

- Severity: High relative to the quality objective
- Area: evaluation
- Evidence:
  - Existing NVIDIA evaluation used one fixed small example.
  - Existing offline evaluation compared limited writer/pipeline behaviour and a small citation-case set.
  - There was no 25-topic dataset, no separate retrieval/writer/critic/revision benchmark, and no JSON/CSV/Markdown benchmark output with median/P95 reporting.
  - Historical latency/token benchmarks used different retrieved evidence, so they were not equivalent quality comparisons.

- Impact: faster reports could be produced by retrieving less or weaker evidence while appearing “optimized”.
- Correction being implemented:
  - Benchmark framework with at least 25 diverse topics.
  - Separate retrieval, writer, critic, revision, and end-to-end categories.
  - Writer/critic/revision comparisons use identical evidence/drafts across models.
  - Machine-readable JSON, CSV comparison, and human-readable Markdown report.
  - Mocked/offline/live results labelled separately; unmeasured metrics marked unavailable.
  - Live benchmark requires explicit authorization/guard and is not run automatically in CI.
- Regression tests required:
  - Benchmark dataset/schema/output tests with mocked providers.
  - Identical-evidence invariant for writer/critic/revision comparisons.
  - No live calls in CI.

### RCA-16 — Progress and quality display did not expose retrieval quality

- Severity: Medium
- Area: frontend transparency
- Evidence:
  - Live progress was node-completion only.
  - Final quality display showed mode/evidence count/review status/attempts/tokens, but not retrieved/accepted/rejected/duplicate counts, coverage, missing angles, supported-claim counts, citation-check counts, or source diversity.
  - “Review passes” was inferred rather than recorded from actual critic executions.

- Impact: users could not see whether a fast report was fast because evidence was missing or rejected.
- Correction being implemented:
  - Persist reproducible retrieval/coverage/quality metadata.
  - Render it in the existing Research Method/quality panel without redesigning the UI.
  - No arbitrary confidence percentages.
- Regression tests required:
  - Quality metadata calculation tests.
  - Browser/UI regression checks for composer position, quality panel, stop behaviour, and mobile layout where available.

## Suspected or unconfirmed contributors

### S1 — Exact malformed planner output in production

- Confidence: High as a mechanism, unconfirmed as the exact event.
- Alternatives:
  - Planner returned `["Which"]`.
  - Planner returned a valid “Which pollutants…” query but a provider degraded it badly.
  - Tavily failed/returned empty and keyless search interpreted the query as a word lookup.
  - Quick mode selected only the first malformed fragment.
- Distinguishing evidence would be stored planner raw output, selected queries, provider name, and per-query results. Those were not stored in state/metadata at the starting commit.

### S2 — Helper-model planner routing increased malformed-output probability

- Confidence: Plausible, unmeasured.
- Planner/paper tasks were routed preferentially to a helper model shortly before the reported regression.
- Without recorded planner outputs or a controlled benchmark, this cannot be blamed conclusively.
- The confirmed defect is acceptance of malformed output, regardless of which model produced it.

### S3 — Search-provider degradation

- Confidence: Possible.
- Tavily quota/failure, DuckDuckGo rate limiting, or Wikipedia backend behaviour could worsen results.
- Provider identity/scores were discarded, so the production path cannot be reconstructed from saved evidence alone.

### S4 — Paper search failed to rescue the report

- Confidence: Likely, exact reason unconfirmed.
- Possible reasons include no usable abstracts, relevance filter returning none, fail-open irrelevant papers, relevant papers below the cap, web-only scope, or dictionary web sources dominating the displayed list.

## Recent-commit assessment

Commits inspected from the starting history include:

- `282bbf7` — frontend composer/Stop-button positioning; no retrieval-quality impact.
- `0962e9e` — evidence reuse on revision, duplicate model-work trimming, stage measurement; reduced calls/latency but made polluted evidence persist through recovery.
- `4434db9` — evidence-gated AI review, targeted draft edits, retry-delay display, definition fast path; did not add general planner schema/query validation.
- `0c81a7d` — provider cooldowns and model-attempt timings; no retrieval relevance/coverage logic.
- `f469dd4` — smaller-task Flash-Lite routing, prompt trimming, rejected-edit explanations; plausible contributor to malformed planner output and weaker evidence packaging, but not a confirmed sole cause.
- `9a6f15f` — opt-in local NVIDIA research/benchmark workflow; production retrieval logic otherwise unchanged, and NVIDIA must remain local/opt-in unless production access and licensing are explicitly confirmed.

No blind revert is recommended. Working improvements — durable jobs, evidence registry, citation IDs, provider timing, workspace UI, follow-up questions, uploads, and safe chart rendering — should be preserved while the defects above are repaired selectively.

## Acceptance criteria mapped to root causes

The repair is not complete until tests demonstrate:

1. An ozone query cannot silently produce irrelevant dictionary sources.
2. Malformed planner output cannot create meaningless searches.
3. A failed search provider cannot generate fabricated evidence.
4. An authoritative source cannot pass solely because of its domain.
5. Missing evidence triggers bounded targeted retrieval where useful.
6. Every displayed citation resolves to a registered source.
7. Valid citations are not rejected because of punctuation/group formatting.
8. Scientific formulas do not automatically trigger numeric mismatch errors.
9. Unsupported claims do not receive approved status.
10. Failed revision preserves valid original content and explains failure.
11. A report is not approved solely because retry budget ended.
12. Existing user features continue functioning.
13. Current UI design remains visually consistent.
14. Quality metrics come from actual measurements.
15. Benchmarks compare models using identical evidence.
16. Provider failures are observable without exposing secrets.
17. Performance work does not silently weaken verification or evidence.
18. Migrations, if any, are backward compatible.
19. Existing saved reports and annotations remain accessible.
20. The application remains deployable on Render/Vercel.

## Limitations of this analysis

- The exact production job's planner response, provider path, and per-query results were not available in the repository.
- Live provider behaviour was not used to establish root causes, per API-usage limitations.
- Semantic embedding ranking was not assumed; the repair uses a lightweight deterministic relevance gate suitable for a resource-constrained backend, with configurable future extension possible after memory/latency evaluation.
- Heuristic relevance/authority scores are ranking signals, not verified probabilities or confidence percentages.
