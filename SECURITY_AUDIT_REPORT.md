# Operational safeguards and remaining limits

This document describes the controls in this revision. It supersedes the earlier development checklist. No independent penetration test or hosted configuration assessment is claimed.

## What the application enforces

- The backend accepts a bounded JSON chart specification. The renderer uses in-memory images and never executes code supplied by a model.
- HTTPS deployments require PostgreSQL and a signing secret of at least 32 characters. Generate a private value for each environment. Local sessions use an ephemeral random value if the secret is omitted.
- The Google OAuth callback returns the application token in the redirect fragment. The client removes it from the address bar and keeps the token in tab-scoped storage. Authenticated API and event requests use bearer headers. Sign-out unmounts the workspace and clears that tab's session. API responses specify no-store.
- Reports, jobs and PDF sessions are scoped to the signed-in account. Each worker must still own a running job to commit its result. Report creation and completion share a transaction.
- PDF input has a 20 MB limit and a maximum of 500 pages and one million extracted characters. Images have a 10 MB limit. Parsing runs off the API event loop.
- Source IDs map to retrieved HTTP or HTTPS destinations. The application checks references and numerical support, and the reviewer sees the passages. Unresolved drafts retain their review status.

## Data handling

Questions and excerpts can reach configured model providers. Searches send query terms to search engines and scholarly indexes. Web matching sends samples of submitted text to Wikipedia and, when configured, Tavily. Images go to Gemini for transcription. An optional welcome email uses Resend. Obtain consent before processing sensitive material.

Report history includes the question, text, excerpts, optional chart, review and usage. Deleting a report removes its saved content. Job records including questions and progress are eligible for cleanup 24 hours after completion, on the next submission. PDF sessions live in memory for up to two hours with lazy expiration and a 50-session cap. Use Remove PDF to delete a session early.

## Before a public launch

1. Limit request sizes at the reverse proxy, use TLS and restrict CORS and frontend CSP to the deployed domains. Restrict database access and test backups.
2. Review log retention, database retention, exports and deletion behavior. Apply resource limits around document processing and monitor memory, latency, usage and failures.
3. Use a shared rate limiter and shared session store before scaling across API processes. Account for database connections, provider limits and job retries.
4. Tab storage is readable by application scripts. A previously issued token remains valid until expiry. Consider server-side revocation and a same-site session architecture for sensitive deployments.
5. Treat passages and model output as untrusted. Verify quotations, claims, attribution and charts against original documents. Run a representative live evaluation before relying on output.
