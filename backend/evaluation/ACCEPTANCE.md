# Research and writing acceptance record

Baseline is Git commit 8bfef58. Candidate is the local working tree for the sodium-ion review. No live generation or external reviewer took part. The historical sodium-ion run is a single observation and is excluded from the tables.

## What was measured

The 10 questions in replay.py use small synthetic excerpts designed to isolate errors. Each question runs three times with a fixed writer and deliberately permissive reviewer. The repetitions measure timing variability only. Five examples should pass. Five should require correction for conflicting cost claims, a partial charge described as full, causation without a control, an unsupported percentage, or an overgeneralized population. Each required correction in corrections.py is scripted from the supplied passage. The fixture tests whether the application requests and rechecks an edit. It cannot measure whether a model will produce that edit.

| Local measurement over 30 trials | Baseline | Candidate |
| --- | ---: | ---: |
| Expected first decision | 18 | 30 |
| First-pass draft flags, including multiple flags per claim | 6 | 18 |
| First-pass simulated calls | 60 | 48 |
| First-pass input token proxy | 32,046 | 30,162 |
| First-pass median / p95 milliseconds | 3.19 / 6.54 | 1.53 / 4.66 |
| Flawed drafts passing after one allowed revision | 12 | 0 |
| Scripted corrections accepted after validation | 3 | 15 |
| Final runs marked unresolved | 0 | 0 |
| Total simulated calls including correction | 66 | 78 |
| Total input / output token proxy | 34,374 / 726 | 43,101 / 975 |
| Local median / p95 including correction, milliseconds | 2.28 / 9.88 | 5.14 / 12.83 |

The baseline missed material errors even when the unresolved count was zero. The candidate paid for more corrections. Local timings exclude inference, networking, retrieval, token counting, queueing and independent verifier calls. The cl100k_base tokenizer approximates prompt and response volume and excludes provider overhead. No provider cost was incurred. Actual cost, latency and model quality are unknown.

Run from backend with requirements-dev.txt installed.

- `python -m evaluation.replay` emits the initial decision trace.
- `python -m evaluation.corrections` emits the correction trace.
- `python -m evaluation.document_replay PATH_TO_PDFS` uses [Attention Is All You Need](https://arxiv.org/pdf/1706.03762) and [BERT](https://arxiv.org/pdf/1810.04805) saved as 1706.03762.pdf and 1810.04805.pdf. Copy the candidate evaluation scripts to the baseline checkout to repeat the comparison.
- `python -m pytest tests/test_live_regressions.py` checks the controlled cases and tool behavior. The full browser test also requires a frontend production build and RUN_BROWSER=1.

Both real PDF files extracted successfully in both versions. A page 7 reference in the first paper and page 1 in the second were retained. Both mocked page 999 answers and fabricated quotations passed through the baseline and were rejected by the candidate. The BERT excerpt describes prior work. Its occurrence in the paper does not establish a limitation of BERT itself. These are extraction and validation checks only.

## Required live evaluation before assigning a rating

Use the ten questions below in Deep mode with the same settings, geography and account tier. Run each three times per version, alternating order. Save original passages, date, model versions, complete reports, flags, elapsed time, token usage, provider errors and revision outcomes. Also replay both writers on the identical frozen sources to separate retrieval changes. Keep failures in the denominator. Do not upload confidential documents.

1. How are sodium-ion batteries changing electric vehicles? Check LFP prices, cold-weather scope, manufacturer, charging range and test conditions.
2. How does ozone recovery differ between Antarctica and the global average? Verify the baseline and projection scenario.
3. What drives urban water demand through 2050? Separate consumption, withdrawals and regional projections.
4. How do school tutoring trials measure learning outcomes? Compare populations and controls.
5. What changed in EU hybrid vehicle registrations over the last two complete years? Separate HEVs from PHEVs.
6. How does seasonal wind generation vary in Great Britain? Check generation versus installed capacity.
7. How does heat pump efficiency vary with ambient temperature? Check rating conditions and units.
8. Which transit evaluations distinguish ridership changes from causal effects? Check comparison groups.
9. What are the limitations of self-attention in the original Transformer paper? Cross-check the linked PDF.
10. Which pretraining limitations does BERT address and which limitations remain? Separate statements about prior work from authors' own limitations.

Two independent subject reviewers should blind-score each version. For each material statement record exact source, passage, conditions, support, contradiction, severity and disposition. Resolve disagreements with a third reviewer. Score scope and factual accuracy (30 points), direct citation support (20), contradiction handling (15), usefulness and specificity (15), latency and reliability (10), and task completion and accessibility (10). Award each component proportionally to passing checks. Record missing evidence as unscored. Avoid assigning an overall score with missing components.

Require at least 90/100 in each of three runs, at least 95% sampled material claims supported, zero critical unsupported or unqualified conflicting claims, and at least 90% requested edits independently confirmed resolved. Require median end-to-end latency <=40 seconds and p95 <=75 seconds. Compare calls, failed runs, unresolved edits and actual provider tokens and cost per completed report. On desktop and mobile, verify keyboard access to issue details and source return, readable contrast, stale-result removal, cancel and retry, and error recovery. Require expert assessment of inferred gaps before claiming novelty. These thresholds are proposed acceptance criteria, not measured product performance.
