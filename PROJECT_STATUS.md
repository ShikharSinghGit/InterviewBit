# PROJECT_STATUS

_Last updated: 2026-11-29_

## Current milestone
**Milestone 2: Resume analysis.** Implemented and verified. **Awaiting approval** to start M3a (Preparation kit & editing).

## Completed milestones
| Milestone | Date | Notes |
|---|---|---|
| M0: Architecture | 2026-11-29 | Approved with conditions: [ADR-0001](docs/adr/0001-m0-approved-decisions.md) |
| M1: Foundation + AI core | 2026-11-29 | Auth, AI provider layer (Ollama), procrastinate jobs, SSE, app shell |
| M2: Resume analysis | 2026-11-29 | Pending owner review/demo |

## Approved decisions
[ADR-0001](docs/adr/0001-m0-approved-decisions.md) · [ADR-0002](docs/adr/0002-procrastinate-job-queue.md)
- 2026-11-29: owner has **no Docker and doesn't plan to use it for now**. All tooling stays native
  (Compose/Colima deferred indefinitely).

Low-risk implementation choices within the approved architecture:
- M1: httpx-based Ollama adapter; shadcn `base-nova` style (Base UI primitives); web port **3100**;
  `openapi-fetch` + `openapi-typescript`; default model **qwen3:8b**.
- M2: `pdfplumber` (MIT; pulls pdfminer.six MIT + pypdfium2 Apache-2.0/BSD) and `python-docx` (MIT)
  for extraction; `@playwright/test` (Apache-2.0) for browser E2E (Chromium download, no Docker).
- M2: resume analysis is a **fixed 3-call workflow** (profile → skills+evidence → insights), not an agent.
- M2: **claimed vs demonstrated is decided by the backend**: a skill is "demonstrated" only if an
  evidence quote (≥ 4 words) is found verbatim (normalised) in the resume text, names the skill,
  and isn't the skills-list line. Unverifiable AI quotes downgrade the skill to "claimed".
- M2: target goals are **versioned**: each save creates a new row and deactivates the previous one
  (one active goal per user, partial unique index), so kits (M3) can reference the exact goal.
- M2: the LLM is told not to extract contact details (data minimisation); analysis is local-only.

## M2 deliverables
- `POST/GET/DELETE /resumes`, `GET /resumes/{id}/analysis`, `POST /resumes/{id}/analyze`,
  `GET /resumes/{id}/file` (owner-only attachment), `GET/PUT /goals/active`.
- Upload security: 5 MB cap enforced by ASGI middleware *before* multipart parsing; extension +
  magic-byte match; DOCX zip-bomb/macro guard; per-user SHA-256 dedup; per-user limit (10);
  random storage keys, 0600 files outside any web root; files deleted with resume/account.
- Extraction: page cap (10), char cap (30k, with warning), min-text check (scanned PDFs get a clear
  message), 60 s timeout, encrypted-PDF message.
- Prompt-injection defences: resume delimited as data in every call, no tools, schema-validated
  output, heuristic detection surfaced as a user-visible warning, scores/levels decided by backend.
- UI: drag-and-drop upload, live analysis progress (SSE), analysis view (profile, skills by
  category with claimed/demonstrated + evidence on demand, strengths, gaps, needs-validation,
  missing info, experience), 3-step progressive goal questionnaire (pre-filled from resume),
  data-driven dashboard journey + target card.

## M2 verification
- Backend: **82 tests pass**; ruff clean; mypy --strict clean.
- Frontend: **17 unit tests pass**; eslint + tsc clean; `next build` succeeds.
- **Playwright E2E: 3/3 pass** against the real stack + real `qwen3:8b` (full journey ≈ 2 min):
  auth guard & error, client-side file rejection, upload → analysis → goal (3 steps) → logout/login
  persistence → dashboard → account deletion.
- Bugs found by tests and fixed: worker crash on failed analysis (expired ORM object after rollback);
  goal form remounting mid-questionnaire; sign-out redirect race adding `?next=`.

## Known issues / limitations
- Scanned/image-only PDFs are rejected (OCR via vision model planned for M8).
- Analysis quality depends on the 8B local model; evidence verification limits hallucinated
  "demonstrated" skills, but summaries/gaps are AI estimates (labelled in the UI).
- Duplicate-email registration reveals existence (needs email verification + provider, later).
- No general API rate limiting yet (login/register only); planned with AI endpoints in M4.
- No email verification / password reset yet.
- No sweeper for job rows left "queued"/"running" if the worker dies mid-job.
- E2E needs API + worker running natively first (web is auto-started by Playwright).
- Hardware: owner states M3 Pro 16 GB (`sysctl` reports Apple M4); owner's spec used for sizing.
- Safari may reject `Secure` cookies on http://localhost (use Chrome/Firefox or `COOKIE_SECURE=false` locally).
- **Git:** remote `origin` → github.com/ShikharSinghGit/InterviewBit set up; nothing committed/pushed
  yet because no git user.name/user.email is configured on this machine.

## Pending approvals
- **Start M3a: Preparation kit & editing** (chunked kit generation job, skill/topic/question
  hierarchy, approval, editor with add/remove/reorder/priority/optional/notes/custom questions,
  operation log + versions + restore, export). Schema per ARCHITECTURE.md §11–12. Proposed new
  frontend dependency at that point: `dnd-kit` (MIT) for drag-and-drop reordering.
