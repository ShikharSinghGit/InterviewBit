# ADR-0006: Scoring, practice mode, and the mock interviewer

- **Status:** Accepted (M5; implements M0 §13.1 and the 1st approved agent in ADR-0001 #4)

## Scoring
1. **Rubrics are code-defined and versioned** (`app/modules/practice/rubrics.py`): conceptual,
   coding, system_design, behavioral, practical, with the weights approved in M0 §13.1.
   Each evaluation stores `rubric_key` + `rubric_version` + per-criterion results.
2. **The model scores criteria, the backend scores answers.** A per-rubric Pydantic model
   (`create_model`) becomes the JSON schema the model is constrained to, so every criterion
   gets a 0–4 score + justification. The backend computes the weighted 0–100 score; any
   "score" the model invents is ignored.
3. **Non-answers** ("idk", skipped, < 3 words) score 0 with `source="auto"` and no model call.
4. **Untrusted answers:** delimited as `<candidate_answer>`; instruction-like text is flagged
   (`flags`). Eval v1: the injection answer scored 0.
5. **Honesty:** `is_validated=false` on all AI evaluations; the UI labels every score as an
   AI estimate. Human/verified sources are reserved (`source in ('human','auto')`).

## Practice mode
- Next question = least-practised first (then mandatory, higher-priority technology/topic,
  kit order); optional topic filter; "different question" excludes the current one.
- Submit → `Attempt` (question snapshot + key points, answer, time) → background evaluation
  job (10–30 s locally) → `Evaluation`. Retry creates a new attempt (history is append-only).

## Mock interviewer (LangGraph)
```
plan → ask → await_candidate ⏸ → record ─┬ answer → assess ─┬ follow-up → await_candidate
                                          │                  ├ next → ask
                                          │                  └ done → wrap
                                          ├ clarify → clarify → await_candidate
                                          ├ skip → advance → ask | wrap
                                          └ end → wrap → END   (then: rubric evaluation + report)
```
- Topics from the kit by interview type (round-robin across technologies, priority first);
  the candidate's own kit questions are used before any generated question.
- `assess` silently judges coverage, decides on ONE follow-up (≤ `max_followups`) and adapts
  difficulty (strong → harder, weak → easier). Never reveals answers or scores mid-interview.
- Each turn is a background job (local turns take 10–20 s; too close to proxy timeouts for
  in-request work). Turn-taking is enforced (409 while the interviewer is thinking).
- After `wrap`: one `Attempt(context="mock")` + rubric `Evaluation` per question (question +
  follow-ups + answers), a summary call, and a report. Checkpoint thread deleted after the
  interview or on failure/account deletion.
- A failed turn ends the session as `failed` (simple and honest; resume-after-failure is a
  possible improvement).

## Evaluation dataset v1
`evals/datasets/answer_grading_v1.jsonl` (16 hand-labelled answers with expected score bands) +
`evals/grading_eval.py`. qwen3:8b: **15/16 in band (94%)**, mean distance 0.6, p50 20 s; miss:
a correct but O(n²) solution scored 20 vs band 30–70 (model is harsh on inefficient code).
