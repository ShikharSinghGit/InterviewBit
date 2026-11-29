# ADR-0007: Progress, revisions and readiness (computed on read)

- **Status:** Accepted (M6; implements M0 §13.2–13.5 and the dashboard requirements)

## Decisions
1. **No projection tables.** Every dashboard number is recomputed on request from source
   records: attempts + evaluations, mentor messages on a topic, kit versions
   (`changed_topic_ids`), completed mock interviews, the active goal. Nothing can drift, and
   results are reproducible from stored data (acceptance #8). At single-user scale this is
   cheap; a cache can be added later without changing semantics.
2. **Pure formulas** (`progress/metrics.py`, `FORMULA_VERSION = 1`) with an explicit `as_of`.
   Unit tests use hand-calculated values. `as_of` also powers the **readiness trend**: each
   weekly point is recomputed using only data up to that date.
3. **Topic status:** not started → in progress (mentor activity or 1–2 answers) → practiced
   (≥3 practice answers) → assessed (≥1 mock-interview answer) → completed (assessed, mastery
   ≥75, nothing due). **Needs revision** overrides when mastery <60, a revision is overdue, or
   the topic's content changed in the kit after the last answer (the M3a promise).
4. **Mastery** = recency-weighted mean score (half-life 14 days; mock answers weight 2).
5. **Revisions** (spaced repetition, derived): last score <60 → 1 day, <75 → 3 days, then a good
   streak gives 7 / 14 / 30 days.
6. **Readiness** (approved formula): 0.35·mastery + 0.25·coverage + 0.30·median(last 3 mocks)
   − 0.10·revision debt, priority-weighted over mandatory topics; confidence band from data
   volume (<5 answers low ±15, <20 medium ±10, else high ±5).
7. **Verdict is deterministic** (low confidence → "not enough data"; ≥75 and debt ≤20% →
   "ready"; ≥55 → "almost"; else "keep preparing"). The AI writes only the narrative, with the
   numbers marked FINAL in its prompt. Reports are frozen snapshots (`readiness_reports`).
8. **Filters:** technology scopes everything; the date range scopes trends/activity only
   (statuses always use the full history, which the UI states).
9. **Next actions** are deterministic: interview soon → overdue revisions → changed topics →
   weak topics → unstarted high-priority topics; a mock interview is suggested after ≥3 topics
   are practised and none in the last 7 days.

## Consequences
- "Assessed" currently means mock-interview evidence; dedicated assessments can plug in later
  as another `Attempt.context` without changing the formulas' shape.
- Dashboard cost grows with history; fine for now, revisit with caching if needed.
