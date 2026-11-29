# ADR-0005: Optional cloud AI, privacy enforcement, and the AI mentor

- **Status:** Accepted (M4; implements ADR-0001 #3)

## Decisions
1. **One generic, disabled-by-default cloud slot.** `config/ai.yaml` defines a provider named
   `cloud` (adapter `openai_compatible`) that is off unless `CLOUD_LLM_ENABLED=true` and an API
   key is set. The owner chooses the vendor via `.env` (Groq / Gemini OpenAI-compatible /
   OpenRouter / later paid APIs). No vendor is chosen in code.
2. **Central enforcement in `AIService`, not in features.**
   - `DataPolicy`: a cloud provider is skipped unless the call context has `allow_cloud`.
   - Redaction: every message sent to a cloud provider is PII-redacted first (emails, phones,
     URLs, the user's own name/email). Local providers receive the original text.
3. **One place decides `allow_cloud`:** `ai_prefs.call_context(user, purpose)` → true only when the
   user enabled cloud, gave explicit consent (versioned, timestamped, audited) and opted in for
   that purpose. `resume_extraction` is **local-only** and cannot be opted in (the full resume).
4. **User control:** opt in per purpose, choose local-first (default) or cloud-first, see a
   per-provider usage table (calls/tokens/estimated cost from `ai_runs`), withdraw any time.
5. **Mentor grounding without the raw resume:** system prompt + `<candidate_context>` (target,
   kit areas, topic in focus, known gaps) + recent history within a character budget.
6. **Streaming:** SSE over POST (`user` → `token`* → `done`|`error`), consumed with fetch + stream
   reader. Replies are persisted even when interrupted (`partial`) or failed (`error`).
7. **Rate limits:** DB-backed per-user windows on mentor messages, AI proposals, kit
   generations and resume uploads (configurable; 429 + Retry-After).
8. **Config from `.env`:** `ai.yaml` interpolation and API-key lookup read the same `.env` files as
   Settings (process env wins); `${VAR:-default}` treats empty as unset.

## Known limitations
- Redaction cannot reliably remove other people's names, employers, clients or free-text
  identifiers. Users are told this before consenting.
- The provider's own data terms apply; some free tiers use submitted data for training.
- Conversation history is truncated (no summarisation yet).
