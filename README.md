# Agentic Research Assistant

Ask a research question, inspect the passages behind an answer and follow up on a saved report. The application uses React, FastAPI and LangGraph.

![Research workspace with a local sample account](docs/workspace.png)

Open **Deep research** below the question to change modes. Quick checks a single draft. Deep allows revisions. Academic defaults to papers and asks the writer to discuss study methods. You can select web sources, papers or both and request a brief, report or comparison.

Use **View sample report** to try the reader before signing in. The sample uses illustrative data. In a saved report, click a citation to inspect its passage, select text to save a highlight and note, or choose Focus for uninterrupted reading. Highlights and notes are stored with the report in your account.

## Working with saved reports

Use the three-dot menu beside a report to rename it, add a folder or tags, or mark it as a favourite. Search matches the original question and these labels. History loads in pages of 50. The report preserves the question used for research.

Open the claim list to compare cited text with available independent checks. A domain count is only a hint about source diversity. An unchecked claim has no independent verdict. Download cited sources in BibTeX or RIS from the report toolbar.

Follow-ups retrieve saved passages and ask a separate model call to check each citation against a verbatim quote. This may use the same provider. If evidence is missing or verification fails, the reader declines to answer. Older reports without saved passages need a fresh research run. Choose **Compare with another report** to include evidence from one of your latest 50 reports. Changing the comparison clears the visible follow-up thread.

See [operations and evaluation](docs/OPERATIONS.md) for Docker Compose, database upgrades, cost controls, browser tests and the evaluation dashboard.

## How a report is built

```mermaid
flowchart LR
    P[Plan] --> R[Retrieve in parallel] --> C[Prepare chart data] --> W[Write with source IDs] --> V[Check citations and review]
    V -->|Revise using existing evidence| W
    V -->|Missing evidence, one web retry| R
    V -->|Approved| A[Reviewed report]
    V -->|Limit reached| D[Draft with review notes]
```

The researcher combines web snippets with paper records from Semantic Scholar, arXiv and OpenAlex. It can locate open copies through Unpaywall. Tavily is optional. When Tavily is unavailable, [DDGS](https://pypi.org/project/ddgs/) searches DuckDuckGo and Wikipedia. The [Tavily search API](https://docs.tavily.com/documentation/api-reference/endpoint/search) also supports the optional web-match tool.

The writer synthesizes retrieved passages directly and cites them by ID. A revision reuses those passages. If the reviewer flags missing evidence, web-enabled research can run one additional search with the original question. Expand Research method on a new report for per-step timings. The live timer includes queue time and the footer measures backend processing. The application supplies the links. Checks flag unknown IDs, uncited lines and numbers absent from cited passages. For short English definition questions, the planner also assesses risk. A low-risk definition can skip the AI critic only when every claim matches a complete cited sentence and at least two distinct hostnames are cited. The reader labels these results as source matches. Matching text does not prove accuracy, agreement or source independence. Uncertain, academic and comparison drafts go through the critic when evidence is available.

The critic identifies specific lines for correction. The writer returns only those edits or a requested missing claim. The application validates the changes, preserves untouched lines and reviews the revised report. Invalid edits leave the original marked for review. A rejected draft keeps the feedback after the revision limit. Even approved reports can contain errors. Check important claims against the original sources.

The chart agent proposes bounded JSON. A fixed Matplotlib renderer checks labels, values and source IDs before producing a PNG. It cannot execute model-written Python.

![Sample report with unresolved reviewer concerns](docs/review.png)

Both screenshots use a local test account and synthetic evidence. In this example, two panels are reported at 18% and 22%. The critic requests independent replication. Reopening the draft preserves that concern.

## Local setup

Use Python 3.11 and Node.js 22. Start with two terminals at the repository root.

### 1. Set up the API

```sh
cd backend
python -m venv .venv
```

Activate the environment with `.venv\Scripts\Activate.ps1` in PowerShell or `source .venv/bin/activate` in Bash. Install the requirements and generate a private signing secret.

```sh
python -m pip install -r requirements-dev.txt
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Copy `backend/.env.example` to `backend/.env` if you have no existing configuration. Paste the generated value into `JWT_SECRET`. Configure these settings privately.

| Setting | Purpose |
| --- | --- |
| `GROQ_API_KEY` | Primary model for reports. Choose a supported model from the [Groq catalog](https://console.groq.com/docs/models). |
| `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` | Required for sign-in. Use a Google OAuth web client and register `http://localhost:8000/auth/callback` as its redirect URI. Add your account as a test user when necessary. |
| `DATABASE_URL` | Defaults to `sqlite:///data.db` in the backend directory. Use a PostgreSQL URL beginning with `postgresql://` for hosted deployments. |
| `TAVILY_API_KEY` | Enables Tavily retrieval and complete web-match scoring. Wikipedia-only checks report partial results. |
| `GOOGLE_API_KEY` | Optional image transcription and Gemini fallback. This key is separate from Google sign-in. See [Google's model list](https://aistudio.google.com/docs/models). |
| `SEMANTICSCHOLAR_API_KEY`, `UNPAYWALL_EMAIL`, `RESEND_API_KEY` | Optional paper search, open-access lookup and welcome email integrations. |

From the backend directory, start the API.

```sh
python -m uvicorn app.main:app --reload --port 8000
```

Check [API health](http://localhost:8000/api/health). This confirms the API is running. Provider access requires separate configuration.

### 2. Start the website

In the second terminal, from the repository root, run

```sh
cd frontend
npm ci
npm run dev
```

Open [the workspace](http://localhost:5173), sign in with Google and submit a question. The frontend uses `http://localhost:8000` for API calls by default. Set `VITE_API_BASE` at build time to change it. Keep private keys on the backend.

## Working with results

- Expand **Source passages** to compare a claim with its snippet or abstract. Use Print / Save PDF to open the browser print dialog.
- **PDF Chat** searches overlapping passages from readable pages. Large documents use selected excerpts. The interface lists pages supplied to the model.
- **Writing Style** describes English sentence uniformity, selected phrases and transitions. It cannot establish authorship.
- **Plagiarism Check** searches up to six long sentences. A complete score represents the unmatched fraction of the sample. Partial checks show coverage and available matches. Legitimate quotations can match.
- **Paraphrase**, **Summarize** and **Research Gaps** also accept PDF or image text. The interface indicates when extracted text exceeds 20,000 characters.

## Verification without accounts

Install the development requirements above. In the frontend directory, run `npm ci` and `npm run build`. Leave ports 5173 and 8000 free. From the backend directory with the virtual environment active, run

```sh
python -m ruff check .
python -m pytest -q
python -m evaluation.run
python -m playwright install chromium
```

To include the browser test, set `$env:RUN_BROWSER="1"` in PowerShell or `export RUN_BROWSER=1` in Bash, then run `python -m pytest -q` again. This uses a temporary SQLite file, a local account and controlled provider responses. GitHub Actions also checks a disposable PostgreSQL instance.

Under Research method, new reports show each model attempt's provider, outcome and duration separately from retry delays. A Gemini timeout or temporary server failure pauses Gemini for 120 seconds within that report. Rate limits respect Retry-After when available. The scheduler uses the first available provider and stops scheduling retries after 100 seconds per model call.

When Google access and fallback are enabled, research planning, paper selection, chart extraction and line edits prefer GEMINI_HELPER_MODEL (default gemini-3.5-flash-lite). Writing and verification prefer Groq. Set the helper variable to an empty string for Groq-first routing everywhere. Provider pricing settings are per provider, so estimates for multiple models may differ from billing.

### Local NVIDIA research prototype

Set NVIDIA_RESEARCH=true and supply NVIDIA_API_KEY in the local backend environment before startup to route research planning, paper selection, chart data, drafting, corrections and review to nvidia/nemotron-3.5-super-vl-120b-a12b. Use only public test material. Prompts and passages go to NVIDIA. Keep the API bound to loopback and use a loopback BACKEND_URL. The hosted app keeps its current providers. Other tools and follow-ups keep their own providers. See [NVIDIA access terms](https://docs.api.nvidia.com/nim/docs/product).

To run one Deep Research report without signing in, run python -m evaluation.nvidia --research "How does pollution affect the ozone layer?" from backend. This uses live search and multiple model requests, then prints the report, review status and usage. The API key prompt hides typing.

For a separate local prototype test, run python -m evaluation.nvidia from backend in an interactive terminal. It reads NVIDIA_API_KEY from the process environment or prompts without echoing. It sends one fixed route comparison to NVIDIA and reports latency and citation format checks. Use --model to select another available model. This does not measure full report latency or factual accuracy. The deployed app does not use NVIDIA.

The offline evaluation tests eight pairs of hand-written examples. For an optional metered experiment, run `python -m evaluation.run --compare-live comparison.json` with Groq configured. This compares a single writer call against the full workflow on the same fixed evidence. The JSON includes drafts, citation issues, latency, usage and available cost estimates. Check claims against the passages manually. This dataset cannot measure live search quality.

## Deployment and upgrades

- Deploy the matching frontend and backend together. Set `FRONTEND_URL`, `BACKEND_URL`, `ALLOWED_ORIGINS`, the Google callback, the frontend API base and the `connect-src` policy in `frontend/vercel.json` for your domains. HTTPS deployments require a private signing secret of at least 32 characters and PostgreSQL.
- Back up the database before upgrading. Startup adds the job table, indexes and a nullable metadata column to reports. Older reports remain readable with unknown review status. Sign in again after upgrading.
- A research submission enqueues work. Reloading the same tab reconnects to its pending job. Stopping cancels the database job. An outstanding provider call may finish but cannot save a cancelled report. Workers reclaim abandoned jobs after 240 seconds and restart from planning, which may incur extra usage.
- Set `JOB_WORKERS` from 1 to 4 per API process. Use one API process for consistent in-memory PDF sessions and rate limits. Each step has a 150-second timeout. The default revision limit is one.
- `MAX_JOB_TOKENS` is a soft budget checked before model calls. In-flight requests can exceed it. Set the optional per-million prices in `.env.example` to estimate usage costs. Estimates exclude search, hosting and unsuccessful requests.

Read the [operational safeguards and limits](SECURITY_AUDIT_REPORT.md) before inviting users.

## Research quality pipeline

The planner returns a validated structured plan and the original question is
always searched as an anchor; malformed planner fragments such as "Which" are
rejected instead of becoming searches. Retrieved web and paper candidates pass
deterministic relevance, canonical/near-duplicate, authority, and diversity
checks before writing. Evidence coverage is assessed by research angle, with
one bounded targeted recovery round when coverage is missing. The critic sees
claims, coverage, cited passages, and relevant uncited evidence. Reports that
cannot be supported are labelled `insufficient_evidence` rather than approved.

Offline benchmark (no live API calls):

```bash
cd backend
python -m evaluation.benchmark --mock --out-dir evaluation/results
```

This writes JSON, CSV, and Markdown results for 25 topics. Mock results validate
the harness only and do not measure real model quality. Live benchmarking is
disabled unless explicitly requested with `--live` and `ARA_BENCHMARK_LIVE=1`.
See `docs/ROOT_CAUSE_ANALYSIS.md` and `docs/CODEX_HANDOFF.md`.


## Report integrity checks

Deep and Academic runs can make one extra completion request if the draft contains empty headings, including after edits. They also check up to 12 causal claim and citation pairs per review in a separate model call. A positive decision requires an exact excerpt. A missing verdict, unavailable verifier or excess pair prevents approval. This is a model-assisted check of cited text. It does not establish scientific truth or independent replication. Quick mode skips those extra model calls.

The editor separates ordinary prose into individual sentences before assigning line numbers. It retries rejected edits once, then can remove individual unsupported statements while keeping adjacent cited findings. A final check also withholds uncited body claims and rejected causal statements when revisions are unavailable. Automatic removals appear in the review summary and prevent approval. If all findings are withheld, the report explains that the evidence was insufficient.

For eligible Deep and Academic questions, a different model provider can compare up to 12 cited claims with up to 12 passages in one batch per review. Causal, quantitative and other higher-risk claims go first. A paper cited elsewhere in the report can support a different claim. The verifier excludes the publishers cited for that claim and matching DOIs, then checks the returned quote against the comparison passage. A copied excerpt cannot corroborate itself. Publisher domains are an approximation of independence. Papers-only searches stay within the paper collection. The reader distinguishes claims without a comparison from inconclusive comparisons.

The backend requests eligible HTTPS citations and closes the connection after reading the headers. It follows up to two redirects, rechecking the destination and public address at each hop. This sends the relevant path and query to each destination. A 404 or 410 triggers correction or a draft warning. Rate limits, access restrictions, unresolved redirects and timeouts do not prove a page is missing. An accessible page may still be inaccurate or irrelevant.

Markdown downloads and copied text include review feedback and missing sections. Reopening a legacy report can identify blank headings locally. Run a fresh search for new evidence, link checks and model review. Existing saved reports are not rewritten.
