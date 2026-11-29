# ADR-0010: SaaS readiness (plans & quotas, admin console, email flows, hardening)

- **Status:** Accepted (M9). Owner decisions of 2026-11-29: config plans + DB grants; admin sees
  aggregates + account operations only; console-only email for now; native deploy plan document.

## 1. Plans and quotas
- **Plans live in `config/plans.yaml`** (version-controlled): `free` (default) and `pro`
  (assigned by an admin; not sold). Each plan maps a feature to limits per window:
  `minute`/`hour`/`day` are rolling, `month` is the calendar billing period (UTC).
- **Postgres stores only assignments and grants:** `users.plan` and `quota_overrides`
  (per user, feature and window; `NULL` = unlimited; optional expiry; reason; who set it).
- **Enforcement counts an append-only ledger, `usage_events`.** The original plan was to count
  existing feature rows, but users can delete those (chats, resumes), which would reset their
  quota. The ledger is written in the same transaction as the action and survives content
  deletion (it goes only with the account). A per-(user, feature) advisory lock makes
  count+insert atomic, so parallel requests can't exceed a limit.
- Usage per **provider** and cost come from `ai_runs` (same user and period); `GET /me/usage`
  shows both. Quota errors are `429 quota_exceeded` with `Retry-After` (end of window/period).
- **No billing tables and no payment gateway.** Extension path: a payment provider's webhook
  sets `users.plan`; `usage_events.plan` already records which plan each action was taken on.
- Plans only change limits. They never enable cloud or paid AI (that still needs server config
  plus the user's consent, ADR-0005).
- The old `*_PER_MINUTE/HOUR/DAY` env settings were removed (ignored if present).

## 2. Admin console
- **Admin = `users.role = 'admin'`, granted only by the operator CLI**
  (`python -m app.cli admin grant|revoke|list`, with confirmation); granting signs the account
  out everywhere. No HTTP endpoint accepts a role (tested).
- `/admin/*` (403 for others): overview (users, active, plan mix, usage by feature, AI by
  purpose and provider with p50/p95 latency and estimated cost, daily cost, job failures and
  stuck jobs), provider health, user list/detail (email, plan, usage counts), change plan,
  suspend (revokes sessions) / reactivate, quota overrides, admin audit log.
- **Every change requires a reason** and writes `admin.*` audit rows (actor, target,
  before/after). Admins can't change themselves or other admins from the web.
- **Privacy boundary:** admin code reads account metadata, the usage ledger, `ai_runs` (holds no
  prompts or outputs) and job status, never resumes, chats, answers or recordings (tested).

## 3. Email verification and password reset
- `EmailSender` interface: `console` (dev, logs links), `smtp` (generic relay via env; none
  chosen), `memory` (tests). No new dependencies (stdlib `smtplib`).
- `auth_tokens`: SHA-256 of a 32-byte token, purpose, expiry, used flag. Single-use; issuing a
  new link retires older ones. Verify 48 h, reset 30 min. Reset revokes all sessions.
- Reset request: identical response for unknown accounts, mail sent in the background,
  per-account cap (3/h) and per-IP cap. Verification is encouraged (banner) but not required yet.

## 4. Hardening (see SECURITY_REVIEW.md)
CSP + COOP + HSTS (prod) headers; production start-up guards; corrected global body limit;
stale-job sweeper (worker, every 10 min) that also releases kits/resumes/interviews/reports.

## 5. Licences and deployment
`scripts/license_audit.py` generates [LICENSES.md](../LICENSES.md) from installed runtime
packages; no AGPL; GPL-3.0 only in TTS (fine for hosting). [DEPLOYMENT.md](../DEPLOYMENT.md):
native processes + systemd, reverse proxy, backups, monitoring. Nothing deployed.

## Consequences
- One more write per metered action (ledger row) and one advisory lock per (user, feature).
- Existing users start this billing period at zero usage (no backfill).
- `pro` is a placeholder; real pricing/entitlements are a product decision.
