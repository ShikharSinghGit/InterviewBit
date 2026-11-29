# PROJECT_STATUS

_Last updated: 2026-11-29_

## Current milestone
**Milestone 9: SaaS readiness.** Implemented, awaiting approval. This completes the M0 roadmap (M1–M9).

## Completed milestones
| Milestone | Date | Notes |
|---|---|---|
| M0: Architecture | 2026-11-29 | Approved with conditions: [ADR-0001](docs/adr/0001-m0-approved-decisions.md) |
| M1: Foundation + AI core | 2026-11-29 | Auth, AI provider layer (Ollama), procrastinate jobs, SSE, app shell |
| M2: Resume analysis | 2026-11-29 | Upload, analysis, claimed vs demonstrated, target goal |
| M3a: Prep kit & editing | 2026-11-29 | [ADR-0003](docs/adr/0003-kit-editing-and-schedule.md) |
| M3b: AI kit modification | 2026-11-29 | [ADR-0004](docs/adr/0004-kit-change-agent.md) |
| M4: AI mentor + cloud option | 2026-11-29 | [ADR-0005](docs/adr/0005-cloud-ai-privacy-and-mentor.md) |
| M5: Practice + mock interviews | 2026-11-29 | [ADR-0006](docs/adr/0006-scoring-practice-and-mock-interviewer.md) |
| M6: Progress & readiness | 2026-11-29 | [ADR-0007](docs/adr/0007-progress-and-readiness.md) |
| M7: Voice interviews | 2026-11-29 | [ADR-0008](docs/adr/0008-voice-interviews.md) |
| M8: Vision & visuals | 2026-11-29 | [ADR-0009](docs/adr/0009-vision-and-visuals.md) |
| M9: SaaS readiness | 2026-11-29 | [ADR-0010](docs/adr/0010-saas-readiness.md) (awaiting approval) |

## Approved decisions
[ADR-0001](docs/adr/0001-m0-approved-decisions.md) · [ADR-0002](docs/adr/0002-procrastinate-job-queue.md) · [ADR-0003](docs/adr/0003-kit-editing-and-schedule.md) · [ADR-0004](docs/adr/0004-kit-change-agent.md) · [ADR-0005](docs/adr/0005-cloud-ai-privacy-and-mentor.md) · [ADR-0006](docs/adr/0006-scoring-practice-and-mock-interviewer.md) · [ADR-0007](docs/adr/0007-progress-and-readiness.md) · [ADR-0008](docs/adr/0008-voice-interviews.md) · [ADR-0009](docs/adr/0009-vision-and-visuals.md) · [ADR-0010](docs/adr/0010-saas-readiness.md)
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

## M9 deliverables
- **Plans & quotas:** `config/plans.yaml` (Free, Pro), `users.plan`, admin `quota_overrides`;
  quotas counted from an append-only `usage_events` ledger (deleting content can't reset them),
  atomic under concurrency (advisory lock); daily + monthly (calendar, UTC) windows; `GET /me/usage`
  (per feature and per AI provider); Settings → Plan & usage. No billing tables, no gateway.
- **Admin console** (`/admin`): aggregates, AI latency/cost by purpose and provider, provider
  health, job failures/stuck jobs, users (email, plan, usage), change plan, suspend/reactivate,
  quota overrides, audit log. Reason required for every change; no access to user content.
  Admins are created only with `python -m app.cli admin grant` (confirmation prompt, audited).
- **Email verification + password reset:** hashed single-use tokens, no account enumeration,
  sessions revoked on reset; console sender in dev, generic SMTP via env (no provider chosen).
- **Hardening:** CSP/COOP/HSTS headers; production start-up guards; body-limit fix; stale-job
  sweeper. [Security review](docs/SECURITY_REVIEW.md) · [licence audit](docs/LICENSES.md) ·
  [deployment plan](docs/DEPLOYMENT.md) (native, nothing deployed).
- Removed: `*_PER_MINUTE/HOUR/DAY` env settings (now in plans.yaml) and `app/core/ratelimit.py`.
- Migrations: `usage_events`, `quota_overrides`, `users.plan`, `auth_tokens`.

## M9 verification
- Backend **237 tests**; frontend **62**; ruff, mypy --strict, eslint, tsc, build clean.
- `pip-audit` (494 Python requirements): no known vulnerabilities. `npm audit`: 0.
- Licence audit: 132 Python + 519 JS runtime packages; no AGPL; 11 flagged and assessed
  (LGPL/MPL/EPL libraries used unmodified; GPL-3.0 only in TTS: fine for hosting).
- Playwright **admin E2E passed** on the real stack (CLI-made admin, plan change, suspension
  enforced on the user's next request, audit trail, forgot-password). Voice + vision E2E pass
  under the new CSP.
- **Full real-model E2E regression after M9: 8/9 passed (18.3 min).** The one failure was the new
  admin test itself: its audit-log check also matched rows from an earlier run (audit rows
  outlive deleted accounts by design). Fixed to match this run's rows; it then passed twice in a
  row against the same database. All 7 existing journeys passed with quotas in place.

## M8 deliverables
- Mentor image questions: attach/paste a PNG/JPEG/WebP; answered by the **local** vision model
  `qwen2.5vl:7b` (purpose `vision`, local-only by policy). Images are re-encoded, metadata-stripped,
  downscaled, owner-only, single-use, and deleted with the conversation/account; 30/hour.
- Mermaid diagrams in mentor answers (strict security level, lazy-loaded, source fallback).
- Scanned-PDF resumes: OCR fallback (≤3 pages via pdfium + vision model) with a "double-check"
  warning; `RESUME_OCR_ENABLED` switch; `resumes.text_ocr` flag.
- Optional topic illustrations: ComfyUI/SDXL adapter + job + gallery UI, **off by default**
  (`IMAGE_PROVIDER=none`); server-built prompts; Ollama models unloaded first; 20/day.
- Settings: "Images & diagrams" card. Migrations: `mentor_attachments`, `resumes.text_ocr`,
  `generated_images`.
- New dependencies: `mermaid` 12.3.0 (MIT; 11.x pulled a KaTeX advisory), `pypdfium2` declared
  directly (was already installed via pdfplumber). New local model: `qwen2.5vl:7b` (Apache-2.0).

## M8 verification
- Backend **215 tests**; frontend **56**; ruff, mypy --strict, eslint, tsc, build clean.
- Real model: scanned, skewed resume → OCR 8/8 lines word-perfect (~31 s/page incl. load).
- **Playwright vision E2E passed with real models** (image → qwen2.5vl answer naming the
  components → Mermaid flowchart rendered as SVG → account deletion).
- Full E2E suite (7 journeys incl. voice) passed with real models after M7 (19.7 min).

## M7 deliverables
- Local speech: mlx-whisper large-v3-turbo (STT, ~1 s warm) and Kokoro ONNX int8 (TTS) behind
  provider-independent interfaces; English + Hindi; no ffmpeg/Homebrew/Docker.
- Browser Silero VAD (self-hosted assets) with generous end-of-phrase wait; transcripts go into an
  editable answer draft; barge-in stops interviewer audio; repeat / mute / pause controls.
- Voice mode for mock interviews; mentor "Read aloud" + dictation; voice engine status in Settings.
- Recording only with explicit per-session consent; clips private, deletable with session/account;
  interview transcript download (.md).
- STT/TTS usage + latency in ai_runs; hourly per-user limits.
- Fixes: microphone was blocked by `Permissions-Policy: microphone=()` since M1 → `(self)`;
  TTS player promise never settled after barge-in; app shell no longer unmounts pages on a
  transient API error (lost the open interview); interview kept in the URL.
- Licensing flag: phonemizer + libespeak-ng (GPL-3.0) run in-process for TTS — fine for SaaS,
  revisit before any distributed (desktop/on-prem) release.

## M7 verification
- Backend **196 tests**; frontend **51**; ruff, mypy --strict, eslint, tsc, build clean.
- Real engines on this machine: English TTS→STT round trip word-for-word; Hindi correct.
- **Playwright voice E2E passed with real engines**: fake mic → Silero VAD → Whisper → answer →
  interviewer → consented recordings + transcript → account deletion.

## M6 deliverables
- Progress computed on read from source records (no projection tables): topic status state
  machine, recency-weighted mastery, spaced-repetition revisions, priority-weighted overall
  progress, readiness (approved formula) with confidence band, deterministic next actions,
  "content changed after you practised" → needs revision (closes the M3a promise).
- Dashboard API with technology / date-range / kit filters; readiness trend recomputed per week
  from history; score trend; activity; strong/weak; revisions due; mock history.
- Readiness reports: deterministic verdict + frozen metrics snapshot + AI narrative; Markdown export.
- UI: Progress page (Recharts, single validated hue, table view per chart, icon+text statuses),
  dashboard summary (readiness, next steps), practice deep links.
- Dev fix: API now runs with `--timeout-graceful-shutdown 3` so long SSE streams can't block
  reloads/restarts (found when the dev server hung on reload).

## M6 verification
- Backend **186 tests** (pure formulas with hand-calculated values; dashboard from stored data;
  reproducibility; edit-after-practice flags revision; reports; isolation). Frontend **46**.
- ruff, mypy --strict, eslint, tsc, build clean. Playwright M5/M6 journey: see next update.
- M5 E2E finding fixed: hidden (Activity-preserved) pages duplicated an accessible name → the
  interview answer box now has its own label.

## M5 deliverables
- Versioned rubrics (conceptual/coding/system design/behavioral/practical); model scores every
  criterion 0–4 (schema-enforced), backend computes the 0–100 score; non-answers auto-0;
  injection flagged; all scores labelled AI estimates (`is_validated=false`).
- Practice mode: least-practised-first question picking, topic filter, timer, background
  evaluation with progress, criterion breakdown, improved answer, retry / next.
- Mock interviewer (LangGraph agent #1): kit-based topics, follow-ups, adaptive difficulty,
  clarify/skip/end, background turns, post-interview rubric evaluation + summary report.
- Attempts + evaluations persisted append-only (raw history for M6 progress).
- Eval dataset v1 + runner: qwen3:8b 15/16 answers within the human-labelled band (94%).

## M5 verification
- Backend **167 tests**; frontend **40 tests**; ruff, mypy --strict, eslint, tsc, build clean.
- Playwright M5 journey (real model): see next status update.
- Known: one unreproduced backend test failure seen once (8 subsequent full runs passed); watching.

## M4 deliverables
- Streaming AI mentor (SSE over POST): conversations, topic-focused chats ("Ask the mentor" from
  a kit topic), quick prompts, stop button, safe Markdown (react-markdown, no raw HTML),
  local/cloud badge per answer; grounded in target, kit areas, topic and gaps (never raw resume).
- OpenAI-compatible adapter (Groq / Gemini compat / OpenRouter / paid later) as ONE generic
  `cloud` slot, disabled by default; enabled only via `.env` (`CLOUD_LLM_*`).
- Central privacy enforcement in AIService: cloud only with per-user consent + per-purpose
  opt-in; PII redaction for every cloud call; resume analysis local-only; local-first or
  cloud-first preference; usage table (where requests went, tokens, est. cost).
- DB-backed per-user rate limits: mentor (8/min, 300/day), AI proposals (20/h), kit generations
  (10/day), resume uploads (20/day). All configurable.
- Fixed: `.env` values were not reaching `config/ai.yaml` (bug since M1); empty env values now
  fall back to defaults; phone-number redaction gap (`+1 (555) …`).

## M4 verification
- Backend **148 tests** (adapter, enablement, redaction, consent/opt-in, cloud-only-with-consent
  and always-redacted, streaming/persistence, grounding, failures, rate limit, isolation);
  ruff + mypy --strict clean. Frontend **36 tests**; eslint + tsc clean.
- Playwright: new mentor journey passes with the real model (streamed answer, persistence,
  privacy settings, deletion).

## M3b deliverables
- Kit-change agent (LangGraph, 2nd approved agent): interpret → validate (≤1 repair) → expand
  (≤4 content calls) → finalise → interrupt for approval → decide. Postgres checkpointer
  (`langgraph-checkpoint-postgres`); threads deleted on every terminal state and on account deletion.
- Model works with handles (S2, S2.T3), never database ids; typed actions only; backend validates
  and converts to the same op language as manual edits (author `ai_proposal`, rows `source=ai`).
- Proposal preview with per-change reason, details and impact; partial approval; reject;
  stale-proposal protection; one in-flight proposal per kit.
- "Regenerate with AI" per technology and "More questions with AI" per topic (deterministic plans
  through the same graph → proposals).
- API: `POST/GET /kits/{id}/proposals`, `GET /proposals/{id}`, `POST /proposals/{id}/approve|reject`.

## M3b verification
- Backend: **128 tests pass** (pure plan validation + full graph with in-memory checkpointer:
  partial approval, repair loop, infeasible requests, reject, stale, section regeneration with
  restorable old ids, failures, isolation, checkpoint purge); ruff + mypy --strict clean.
- Frontend: **30 unit tests pass**; eslint + tsc clean; `next build` succeeds.
- **Playwright** kit journey now includes "Add Docker" via AI proposal → apply → v3 → restore
  (passed with the real model, 9.2 min). 0 leftover checkpoints afterwards.
- Found and fixed: kits models were missing from the model registry (worker-safety regression
  test extended); a variable reused across match branches with different types (caught by mypy).

## M3a deliverables
- Kit generation job (1 plan call + 1 call per technology; ~5 min on qwen3:8b), all-or-nothing,
  live progress; backend guarantees (dedupe, caps, clamped estimates, Behavioral + System Design
  for senior+); only analysis summary + goal sent to the model (no raw resume text).
- Editable kit: add/rename/remove/reorder technologies (drag & drop + keyboard), priority,
  optional/mandatory; add/edit/remove/reorder/move topics; minutes; personal notes; add/remove
  custom questions; preparation duration. Draft → approve.
- Operation language + atomic apply with row lock and `expected_version` (409 on stale edits);
  immutable version history with snapshots; restore = new version with the SAME ids;
  changed-topic detection (content hash) returned per edit and stored per version.
- Deterministic schedule (learning order, weekly revision + self-assessment, final mock-interview
  days, capacity warnings, completion criteria); Markdown export; dashboard step 3 live.
- API: `POST/GET /kits`, `GET /kits/current|{id}`, `POST /kits/{id}/ops|approve`,
  `GET /kits/{id}/versions[/{n}]`, `POST /kits/{id}/versions/{n}/restore`,
  `GET /kits/{id}/schedule|export.md`.

## M3a verification
- Backend: **110 tests pass** (kit generation guarantees, every op, atomic rejection of invalid
  batches, version conflicts, restore id stability, cross-kit/cross-user isolation, schedule as a
  pure function); ruff + mypy --strict clean.
- Frontend: **24 unit tests pass**; eslint + tsc clean; `next build` succeeds.
- **Playwright: 4/4 pass** with the real model (7.8 min total), incl. generate → edit → approve →
  schedule → restore → export → dashboard → delete account.
- Bugs found and fixed: FK insert ordering (no ORM relationships → staged flushes), expired
  server-generated columns after commit, duplicated level in kit title, SQLAlchemy 2.1
  deprecations, React Compiler ref-lint with dnd-kit.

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
- AI proposals take ~1–3 min on the local model; quality depends on the 8B model (every change is reviewed by you).
- Kit generation takes ~5 min on a local 8B model; large edits are many round trips (≤50 ops/batch).
- Schedule is computed for 'today'; completion tracking arrives with M5/M6.
- Scanned PDFs: OCR reads the first 3 pages only; handwriting untested.
- Image generation untested against a real ComfyUI/SDXL (owner chose to skip it for now; stays off).
- Analysis quality depends on the 8B local model; evidence verification limits hallucinated
  "demonstrated" skills, but summaries/gaps are AI estimates (labelled in the UI).
- Duplicate-email registration still reveals existence (fix once a real email provider is set up).
- Non-AI endpoints have no per-IP rate limit in the app (reverse proxy, see DEPLOYMENT.md).
- CSP allows inline scripts (Next.js); nonce-based CSP is a follow-up.
- Email verification isn't required to use the app (banner only).
- Run the API with `--timeout-graceful-shutdown 3` (README) so SSE streams can't block reloads.
- E2E needs API + worker running natively first (web is auto-started by Playwright).
- Hardware: owner states M3 Pro 16 GB (`sysctl` reports Apple M4); owner's spec used for sizing.
- Safari may reject `Secure` cookies on http://localhost (use Chrome/Firefox or `COOKIE_SECURE=false` locally).
- **Git:** pushed to github.com/ShikharSinghGit/InterviewBit (`main`). Repo-local identity: ShikharSinghGit + GitHub noreply email.

## Pending approvals
- **M9 milestone approval.**
- Before real users: choose hosting, an SMTP provider and AI serving (DEPLOYMENT.md §5), and get an external penetration test.
- ComfyUI + SDXL: skipped by owner (2026-11-29); illustrations stay off.
- **Which cloud provider (if any) to enable** for the optional slot: owner's decision; terms to
  be re-verified at that time. Until then everything runs locally.
