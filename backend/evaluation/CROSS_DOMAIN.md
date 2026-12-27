# Cross-domain evidence checks

Baseline commit 827c7d4. The candidate is the feature/evidence-first-reports branch.
Both versions ran against the same fixtures in the same Python environment. For the baseline,
export app and evaluation with git archive, then copy the three probe modules into evaluation.

## What changed in the validator

Each pair contains a passage, a faulty claim and a compatible one. A flag means
check_draft requested attention. It does not determine truth. The source probes use
manually paraphrased passages, with original links in source_probes.py.

| Offline set | Baseline faulty claims flagged | Candidate faulty claims flagged | Compatible claims flagged, both versions |
| --- | ---: | ---: | ---: |
| 12 synthetic development pairs | 3/12 | 12/12 | 0/12 |
| 6 publication-based development pairs | 1/6 | 6/6 | 0/6 |
| 10 additional synthetic pairs | 1/10 | 7/10 | 0/10 |

The first two sets informed rule development. The final set exposed three unresolved
meaning changes involving ownership, season and direction. Deep review routes those examples
to the model for a direct citation check. An offline test verifies dispatch and safe handling
of an unavailable provider. Whether a model can resolve them remains unmeasured.
These examples are English and deliberately small. They are regression tests, not a random
sample, independent validation, or a score for the product.

## Fixed replay

The existing replay.py uses a scripted writer and reviewer on ten topics repeated three times.
Before and after, 30 of 30 first decisions matched the fixtures. Both made 48 simulated
calls with 18 first-pass flags. The cl100k_base proxy for prompt inputs fell from 34,998
to 25,038 tokens. Median local processing time was 0.644 vs 0.634 ms and p95 was 1.057 vs
1.675 ms. This timing omits network calls and generation. Live verification can use more
calls, including a second provider and bounded recovery searches.

Run from backend with python -m evaluation.support_cases, python -m evaluation.source_probes,
python -m evaluation.transfer_probes, python -m evaluation.replay and
python -m pytest tests/test_cross_domain_support.py. Set RUN_BROWSER=1 for the full suite
after building the frontend and installing a supported browser.

## Release evaluation still needed

Freeze at least 30 unseen questions across ten fields with balanced factual, comparative,
time-sensitive and deliberately underdetermined tasks. Include multilingual queries.
Run both revisions on identical evidence first, then test fresh retrieval separately.
Repeat three times with identical model settings and no cache hits. Randomize report order.
Two independent reviewers should label each material assertion against the original
publication, adjudicate disagreement and record omitted key facts. A refusal on an answerable
question counts against usefulness. Count false approvals and unsupported claims separately.

Proposed gates for a 9/10 target include at least 90% directly supported material assertions,
90% citation completeness and 90% correct conflict handling, no critical false approvals,
and a median blinded usefulness rating of at least 4.5/5. Report per-field counts,
uncertainty, reviewer agreement, unresolved issues, p50/p95 latency and real provider usage.
These thresholds are proposed targets and have not been measured on hosted reports.

Method references include [FActScore](https://aclanthology.org/2023.emnlp-main.741/),
[ALCE](https://aclanthology.org/2023.emnlp-main.398/) and
[DeepResearch Bench](https://arxiv.org/abs/2506.11763).
