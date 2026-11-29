# ADR-0003: Preparation kit editing, versioning and schedule

- **Status:** Accepted (implements ADR-0001 #5 in M3a)

## Decisions
1. **Operation language.** Every kit change (manual edit now, AI proposal in M3b) is a typed
   operation (`add_skill`, `update_topic`, `move_topic`, `remove_question`, `set_duration`, …),
   validated by Pydantic (unknown fields/ops rejected) and then against the kit's own rows.
2. **Atomic, optimistic-concurrency writes.** `POST /kits/{id}/ops` locks the kit row
   (`SELECT … FOR UPDATE`), requires `expected_version == current_version` (else 409
   `version_conflict`), applies all ops, renumbers positions, writes one `kit_versions` row with
   a full snapshot, and commits. Any invalid op rejects the whole batch.
3. **Stable identities.** Deletions are soft (`deleted_at`). Restoring version N re-activates the
   same rows by id and becomes a NEW version (history is append-only). Progress (M5/M6) will key
   on these ids, so edits/restores never reset it.
4. **Content-change detection.** `kit_topics.content_hash` (title + description) is compared
   before/after each version; changed topic ids are returned and stored on the version, so M6 can
   flag previously completed topics for revision and ask before regenerating plans.
5. **Approval semantics.** A generated kit starts as `draft`. Approving makes it `active`. The
   user's own edits to an active kit are approved by definition (they made them). AI-proposed
   changes (M3b) must go through an explicit approval step, never this path.
6. **Generation = fixed workflow.** 1 planning call + 1 call per technology (topics + questions),
   bounded by `KIT_MAX_SKILLS`, `KIT_MAX_TOPICS_PER_SKILL`, `KIT_QUESTIONS_PER_TOPIC`. The backend
   dedupes, clamps estimates, and guarantees a Behavioral track (and System Design for senior+).
   Only the analysis summary and goal are sent (no raw resume text). All-or-nothing persistence.
7. **Schedule is derived, not stored.** A pure function builds the day-by-day plan from the kit +
   goal (window, hours/week, priorities, weekly revision/assessment days, final mock-interview
   days, capacity warnings). It's always consistent with the latest kit and reproducible.
   Alternative (stored `plan_items`) was rejected for M3a: it would need its own sync logic. M6
   can persist completion state separately if needed.
8. **One current kit.** Generating a new kit archives previous ones (read-only, history kept).

## Consequences
- Large kits mean many ops round-trips for bulk edits; batches of up to 50 ops are allowed.
- Snapshots duplicate data per version (small JSON; acceptable). Pruning can come later.
- Real-model generation takes several minutes on a 16 GB Mac (background job + live progress).
