# Security review (M9)

- **Date:** 2026-11-29 · **Scope:** whole app at the end of M9 (API, worker, web, config, dependencies)
- **Method:** code walk-through against the checklist below, automated dependency scans,
  targeted tests for every fix. Not a penetration test: get an external one before real users.

## Fixed during this review

| # | Finding | Severity | Fix | Test |
|---|---|---|---|---|
| 1 | Users could reset AI quotas by deleting their own content (limits counted feature rows such as chat messages and resumes). | Medium | Quotas now count an append-only usage ledger (`usage_events`) that users can't delete. | `test_deleting_content_does_not_reset_the_quota` |
| 2 | Parallel requests could exceed a limit (count-then-insert race). | Low | Transaction-scoped advisory lock per (user, feature) around count + insert. | `test_parallel_requests_cannot_exceed_the_limit` (8 parallel requests, limit 3 → exactly 3) |
| 3 | Global request-body limit (5.25 MB, sized for resumes) rejected valid mentor images (8 MB allowed) with a confusing error. | Low (availability) | Limit derived from the largest legitimate upload (resume, image, voice). | `test_large_but_allowed_image_is_not_blocked_by_body_limit` |
| 4 | No Content-Security-Policy on the web app. | Medium (defence in depth) | CSP: own origin only for scripts, connections, images, media, workers; no framing, no plugins, no foreign form posts. Plus COOP and HSTS in production. | Real-browser E2E (voice/WASM, Mermaid, images) passes under the CSP |
| 5 | Production could start with development-only settings (console email would log reset links). | Medium | Startup refuses `ENV=production` unless cookies are Secure, email is SMTP, and URLs/origins are https. | `test_production_refuses_dev_settings` |
| 6 | Stuck jobs after a worker crash blocked users (e.g. a kit stuck in "generating"). | Low (availability) | Periodic sweeper fails stale jobs and releases the rows waiting on them. | `test_sweeper_fails_stale_jobs_and_unblocks_their_rows` |

## Checklist (what was verified)

**Authentication & sessions**
- Argon2id password hashing; dummy hash for unknown emails (timing); login/register/reset rate limits per email and IP (DB-backed).
- Opaque session tokens, only SHA-256 stored; HttpOnly + Secure + SameSite cookies; idle and absolute expiry; logout-everywhere.
- CSRF: synchronizer token on every unsafe request; Origin check on unauthenticated POSTs.
- **New:** email verification and password reset use 32-byte single-use tokens, stored hashed, short expiry (48 h / 30 min); only the newest link works; reset revokes every session; the reset request returns the same response for unknown emails and sends mail in the background, so neither content nor timing reveals much (a few extra DB writes remain for real accounts); per-account cap prevents mail-bombing. Token pages strip the token from the URL and send `Referrer-Policy: no-referrer`.

**Authorization**
- Every user-data query is scoped by `user_id`; cross-user access tests exist per module (resumes, kits, chats, attachments, interviews, recordings, illustrations, jobs).
- **New admin role:** granted only by the operator CLI (`python -m app.cli admin grant`), never via HTTP; a test asserts no request schema accepts `role`. Admin routes return 403 to everyone else. Admins can't modify themselves or other admins from the web. Every admin action requires a reason and is audit-logged.
- **Admin privacy boundary:** the admin module reads only account metadata, the usage ledger, `ai_runs` (no prompts or outputs are stored there) and job status. A test checks it imports no content modules, and that no admin response contains a user's chat text.

**Quotas (billing readiness)**
- Enforced on the server from the ledger; the client sends no limit or plan values. Plans never enable cloud or paid providers (cloud still needs server config plus user consent).

**Input handling**
- Uploads: magic-byte sniffing, size limits, DOCX zip-bomb guard, PDF page cap, images re-encoded with metadata stripped, WAV strictly validated.
- AI output rendered as Markdown without raw HTML; Mermaid in strict mode; prompt-injection heuristics on resumes; resume/image text treated as data in prompts.
- SQL via SQLAlchemy parameters; admin search escapes `LIKE` wildcards.

**Privacy**
- Local-only purposes (resume analysis, vision) can never use cloud; cloud calls are PII-redacted.
- Recordings only with per-session consent; account deletion removes rows and files (resumes, recordings, images, illustrations) and agent checkpoints.
- Logs: no prompts, resumes or tokens (except the dev-only console email sender, blocked in production).

**Dependencies** (2026-11-29)
- `pip-audit` on 494 resolved Python requirements: **no known vulnerabilities**.
- `npm audit` (all dependencies): **0 vulnerabilities**. Mermaid pinned to 12.3.0 to avoid a KaTeX advisory in 11.x.
- License audit: see [LICENSES.md](LICENSES.md).

## Open items (accepted for now, track before launch)

| Item | Risk | Plan |
|---|---|---|
| CSP still allows inline scripts (`'unsafe-inline'`), needed by Next.js bootstrapping. | XSS impact is reduced (no exfiltration to other origins) but not eliminated. | Move to per-request nonces via the Next.js proxy when we accept dynamic rendering of all pages. |
| Registration reveals whether an email exists (409). | Account enumeration. | Switch to "check your inbox" sign-up once a real email provider is configured. |
| No email-verification requirement for using the app. | Throwaway accounts can use free quotas. | Optionally require verification for AI features once email is live. |
| No general per-IP rate limit for non-AI endpoints. | Request floods. | Reverse proxy limits in deployment (see DEPLOYMENT.md). |
| Kokoro TTS runs GPL-3.0 espeak-ng in-process. | Licence, only if distributed. | Separate process or replacement before any desktop/on-prem release. |
| No external penetration test; no MFA. | — | Before public launch. |
