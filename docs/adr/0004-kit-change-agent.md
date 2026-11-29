# ADR-0004: Kit-change agent (LangGraph, human-in-the-loop)

- **Status:** Accepted (M3b; the 2nd of the two approved agents in ADR-0001 #4)

## Graph
```
START → interpret ─┬─ deterministic modes ─────────────────────► expand
                   └─► validate ─┬─ errors & attempts < 2 ─► interpret (repair, errors fed back)
                                 └──────────────────────────► expand → finalise ─┬─ nothing ─► END
                                                                                 └► await_approval
await_approval: interrupt() — state checkpointed in Postgres; the worker process exits
Command(resume={action, indexes}) from the API → decide → END
```
- **interpret** (LLM): request + compact kit listing → `ChangePlanOut` (typed actions).
- **validate** (code): resolve handles, required fields, caps, duplicates, drop changes to
  removed technologies. Errors go back to interpret once (bounded repair loop).
- **expand** (LLM, ≤4 calls): write content for new technologies/topics/questions.
- **finalise** (code): persist the proposal (preview + exact ops) as `ready`.
- **await_approval** (interrupt): pure, no side effects (it re-runs on resume).
- **decide** (code): lock proposal, check `base_version == kit.current_version` (else `stale`),
  apply the selected changes through the normal ops engine as ONE version (`ai_proposal`).

## Key decisions
1. **Handles, not ids.** The model sees `S2`, `S2.T3`; the backend maps them to UUIDs. The model
   cannot reference rows outside the kit and never sees database identifiers.
2. **Same operation language as manual edits** (ADR-0003), so AI changes get identical
   validation, atomicity, history and restore. AI-created rows are marked `source = "ai"`.
3. **Partial approval.** Each proposed change carries its own ops; the user ticks which to apply.
4. **Stale protection.** Proposals are bound to the kit version they were made for.
5. **Section regeneration** (`regenerate_skill`, `more_questions`) reuses the graph with a
   deterministic plan (no interpret step) and results in a proposal like any other.
6. **Bounds:** ≤2 interpret attempts, ≤4 expansion calls, ≤12 changes, ≤5 new topics/questions per
   change, `recursion_limit = 15`, per-call timeouts, one in-flight proposal per kit.
7. **No tools / no autonomous writes.** Agency = conditional routing + repair loop + human
   interrupt. With an 8B local model, free tool calling would be less reliable than typed plans.
8. **Privacy.** LangGraph checkpoints (its own `checkpoint*` tables, created by `saver.setup()`)
   hold working state only until a decision; threads are deleted on any terminal state and on
   account deletion. The durable record is `kit_change_proposals` (cascades with the user).

## Consequences
- Approval resumes the graph inside the API request (fast: DB work only, no LLM).
- LangGraph adds `langgraph`, `langgraph-checkpoint-postgres`, `langchain-core` (all MIT) and a
  small psycopg connection pool per process.
