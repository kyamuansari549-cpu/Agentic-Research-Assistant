# Launch checks

## Local evidence

Run from backend with the development dependencies installed. Run python -m evaluation.run and python -m pytest. Set RUN_BROWSER=1 and BROWSER_CHANNEL=chrome to include the local browser workflow. Build frontend first. Provider responses in these tests are controlled.

Run python -m evaluation.paper_audit PDF_FOLDER NEW_FILE.csv with 1706.03762.pdf and 1810.04805.pdf from arXiv in PDF_FOLDER. The output is deliberately created exclusively to protect completed reviews. The test uses the first page of each PDF and fixed claims, including switched metrics, an invented number and a wrong paper. Before the named-result check two swapped metrics escaped detection. Afterward six of six decisions matched developer expectations. These cases were used during development and cannot estimate generalization.

Give separate copies to two independent subject specialists. Record identity or reviewer ID and expertise. Rate each of factual correctness, passage support and scope as yes, no or uncertain, with the page and reason. Check the original paper and distinguish an accurate claim with a wrong citation from a false claim. Preserve disagreements and have a third specialist adjudicate. Report false acceptances, false rejections and uncertain counts separately. Repeat on unseen papers and model-generated claims before publishing any accuracy estimate. No expert labels have been collected.

## Shared state and spending

Set SHARED_STATE=true on every worker using the same DATABASE_URL after approving PDF retention. This moves extracted PDF text and per-user request buckets into SQL. Local defaults retain the prior in-memory behavior. Schema creation runs at init_db. Sessions expire after two hours with a global cap of 50, oldest first. Expired rows are purged on lookup or upload. Schedule periodic deletion for idle periods and define backup retention separately. Limit access to the database. Local concurrency tests used SQLite. Validate PostgreSQL locks, refill, tenant isolation, retention and failover under load before scaling. This does not turn the job executor into a distributed queue.

Set MAX_RUN_USD and REQUEST_CEILING_USD together. The second is a JSON object mapping each enabled provider (cloudflare, gemini, groq, nvidia, tavily) to its conservative maximum USD charge per request across enabled models, prompt sizes, output limits and extra fees. Use verified contract prices. Missing rates block dispatch under a cap. Every research attempt including retries reserves its full ceiling without refund. The reserved_usd field is separate from measured usage. Caps default off and apply to tracked research model and Tavily calls only. Configure vendor billing limits separately. Standalone tools and infrastructure are outside this budget.

## Hosted and independent checks pending

The existing public site passed guest navigation to a login prompt and sample source opening. It does not contain these local changes. On approved staging, run signed-in research with real providers, refresh during progress, open both evidence columns, save a flag and correction, reload, and verify original content and status are unchanged. Verify deletion and account isolation with separate test users. Repeat through different workers with an uploaded PDF and exercise budget exhaustion. Collect per-stage p50 and p95, missing usage, dollars, unresolved edits and blinded support ratings across repeated identical inputs. Keep launch blocked on unresolved data exposure, budget bypass or unsupported high-impact claims.

Independent review brief for an authorized reviewer. Assess authentication and session lifetime, cross-account report and PDF isolation, text retention, notes and export rendering, provider data handling, concurrency and budget enforcement. Record build ID, scope, findings, severity, remediation and retest evidence. No reviewer has been contacted.
