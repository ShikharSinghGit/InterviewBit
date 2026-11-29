# ADR-0001: Milestone 0 approved decisions

- **Status:** Accepted (2026-11-29, by project owner)
- **Context:** docs/ARCHITECTURE.md §21

| # | Decision | Notes / conditions from approval |
|---|---|---|
| 1 | Modular monolith (FastAPI) + worker; Next.js UI only; Next.js + TS + Tailwind + shadcn/ui + TanStack Query + Recharts; FastAPI + Pydantic + async SQLAlchemy + Alembic; Python 3.13 | Pin Python and lock dependencies; no unnecessary microservices |
| 2 | Own auth: Argon2id, server-side sessions, HttpOnly + Secure + SameSite cookies, CSRF, expiry, login rate limiting | Google login not in MVP; keep extensible (nullable `password_hash`, future `auth_identities`) |
| 3 | Local-only by default; cloud LLM requires explicit consent; per-user provider config & privacy controls; PII redaction before third-party calls (limitations documented) | Never send resume data externally silently. Enforced now by `DataPolicy` (cloud skipped unless `allow_cloud`); consent UI in M4 |
| 4 | Exactly two LangGraph agents in MVP (mock interview, kit change) | Progress/dashboard/readiness = deterministic services. New agents need discussion |
| 5 | Kit versioning: relational live tables + immutable snapshots | Never silently overwrite; preserve history & progress |
| 6 | Reordered roadmap with approval checkpoints | Demonstrate each milestone before proceeding |
| 7 | Native dev now; Docker Compose + Colima later | |
| 8 | Job queue: `procrastinate` on PostgreSQL | Integration & trade-offs: see ADR-0002 |
| 9 | Coding questions: AI review without execution in MVP | Browser sandbox evaluated later |
| 10 | Hardware for model sizing: MacBook Pro **M3 Pro, 16 GB** (owner-stated) | `sysctl` reported "Apple M4"; owner's spec is authoritative |
| — | Ollama is the LLM for now; replaceable via configuration | Purpose → provider chain in config/ai.yaml |

Standing rules: no paid services/APIs/infrastructure without explicit approval; major architectural
changes require alternatives, trade-offs, security implications and cost estimates first.
