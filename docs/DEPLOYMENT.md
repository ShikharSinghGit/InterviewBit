# Deployment plan (native, no Docker)

_Status: plan only (M9). Nothing is deployed and nothing paid is set up. Every hosting, email or
model-serving choice below needs the owner's approval first, with prices verified at that time._

## 1. What runs

| Process | Command | Scale notes |
|---|---|---|
| **web** (Next.js) | `npm run build && npm run start -- -p 3100` | stateless; 1+ instances |
| **api** (FastAPI) | `uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 2 --timeout-graceful-shutdown 10` | stateless; SSE needs no buffering at the proxy |
| **worker** (procrastinate) | `uv run python -m app.worker` | runs AI jobs **and** the stale-job sweeper (every 10 min); concurrency 1 per GPU |
| **PostgreSQL 18** | managed or self-hosted | the only stateful service: data, job queue, agent checkpoints, quotas |
| **Ollama** | `ollama serve` (+ the models) | GPU/Apple-silicon host; see §5 for alternatives |
| file storage | local disk (`STORAGE_DIR`) | single host only; move to S3-compatible storage before running 2+ API hosts |

Migrations (before starting new code): `cd apps/api && uv run alembic upgrade heads`.

## 2. Topology (single host, first users)

```
Internet ──HTTPS──▶ reverse proxy (Caddy or nginx: TLS, HSTS, rate limits, body size)
                        │
                        ├──▶ web :3100   (only public upstream; it proxies /api/* to the API)
                        │
                  api :8000 ◀── private network only
                        │
     Postgres ◀─────────┼──────────▶ worker ──▶ Ollama :11434 (localhost only)
                        │
                   storage dir (not web-served)
```

- Only the reverse proxy listens publicly. API, worker, Postgres and Ollama bind to localhost or a private network.
- Process supervision: **systemd** units on Linux (or launchd on macOS) with `Restart=on-failure`, one per process. Logs to journald; `LOG_JSON=true`.

## 3. Configuration and secrets

- Production config via environment (systemd `EnvironmentFile=` readable only by the service user), never committed.
- **The API refuses to start** with unsafe production settings (`ENV=production` requires `COOKIE_SECURE=true`, `EMAIL_PROVIDER=smtp`, https `APP_BASE_URL` and `ALLOWED_ORIGINS`).
- Secrets: `DATABASE_URL`, `SMTP_PASSWORD`, `CLOUD_LLM_API_KEY` (only if cloud is ever enabled). Rotate on staff changes.
- First admin: `uv run python -m app.cli admin grant you@company.com` on the server (shell access = trust boundary).
- Plans: edit `config/plans.yaml` in git, deploy, restart API + worker.

## 4. Reverse proxy requirements

- TLS (Let's Encrypt via Caddy is free), HTTP→HTTPS redirect, HSTS (the web app also sends it in production).
- Client IP: the API honours `X-Forwarded-For` only from addresses in `TRUSTED_PROXIES` (the reverse proxy and the Next.js host). Don't enable uvicorn's `--proxy-headers` as well. Login/reset rate limits and audit logs depend on this being right.
- SSE routes (`/api/v1/jobs/*/events`, mentor messages): disable response buffering, read timeout ≥ 5 min.
- Request body cap ~9 MB (largest upload: 8 MB image).
- Generic per-IP rate limit (e.g. 20 req/s burst) as the first line; app-level quotas still apply.

## 5. AI serving options (decision deferred: needs measurements + approval)

| Option | Cost shape | Notes |
|---|---|---|
| Ollama on a rented GPU / Apple-silicon host | fixed monthly | simplest; same models as dev; size by concurrent users (one 8B model ≈ 1–2 parallel requests at good latency) |
| Keep local models for privacy-sensitive purposes, cloud API for the rest | pay per token | already supported: `config/ai.yaml` + user consent + PII redaction; resume analysis and vision stay local by policy |
| vLLM or llama.cpp server | fixed monthly | higher throughput than Ollama on NVIDIA; needs an `openai_compatible` provider entry only |

Use the admin console's AI usage and cost-per-purpose numbers from real usage to decide.

## 6. Backups and recovery

- Postgres: nightly `pg_dump` (or provider snapshots) + WAL/PITR if available; keep 7 daily + 4 weekly; **test a restore monthly**.
- Storage directory: nightly sync to off-site storage; deleted accounts' files must not resurface (sync with delete, retention ≤ 30 days).
- Recovery order: Postgres → migrations check → API → worker → web. The sweeper fails jobs interrupted by an outage.

## 7. Monitoring

- Health: `GET /api/v1/health` (liveness), admin **Providers** panel (model reachability).
- Admin **Overview**: failed/stuck jobs, AI latency p50/p95, error rates, cost per purpose and per day.
- Alerts (later): API 5xx rate, stuck jobs > 0 for 30 min, Postgres disk > 80%, certificate expiry.

## 8. Release checklist

1. `uv run pytest && uv run ruff check . && uv run mypy app`; `npm test && npm run lint && npm run typecheck && npm run build`; E2E against a staging stack.
2. `uv run python ../../scripts/license_audit.py`; `npm audit`; `uvx pip-audit -r <(uv export --no-dev --no-hashes)`.
3. Back up the database, then `alembic upgrade heads`.
4. Restart worker, API, web (in that order); smoke test sign-in, mentor reply and a job.

## 9. Containers later?

The owner prefers native tooling. Nothing here needs Docker. If a host later requires images,
the process table in §1 maps one-to-one to containers.
