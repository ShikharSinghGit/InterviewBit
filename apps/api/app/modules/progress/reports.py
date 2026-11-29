"""Readiness verdict (deterministic), AI narrative (explanation only), Markdown export."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.ai.service import AIService
from app.ai.types import AICallContext, Message
from app.modules.progress.service import DashboardOut

PURPOSE = "readiness_report"
Verdict = Literal["ready", "almost", "keep_preparing", "not_enough_data"]
VERDICT_TEXT = {
    "ready": "Ready to start interviewing",
    "almost": "Almost ready: close the remaining gaps first",
    "keep_preparing": "Keep preparing before interviewing",
    "not_enough_data": "Not enough practice data yet to judge",
}


def verdict(d: DashboardOut) -> Verdict:
    """Rule (formula v1): needs evidence first, then the readiness score decides."""
    r = d.readiness
    if r.confidence == "low":
        return "not_enough_data"
    if r.score >= 75 and r.debt <= 0.2:
        return "ready"
    if r.score >= 55:
        return "almost"
    return "keep_preparing"


def metrics_snapshot(d: DashboardOut) -> dict[str, Any]:
    return {
        "readiness": d.readiness.model_dump(),
        "overall_progress": d.overall_progress,
        "status_counts": d.status_counts,
        "evaluations": d.evaluations_total,
        "questions": {"total": d.questions_total, "attempted": d.questions_attempted},
        "strong": [{"title": t.title, "mastery": t.mastery} for t in d.strong],
        "weak": [{"title": t.title, "mastery": t.mastery} for t in d.weak],
        "pending_revisions": [t.title for t in d.pending_revisions],
        "skills": [
            {"name": s.name, "progress": s.progress, "mastery": s.mastery} for s in d.skills
        ],
        "days_to_interview": d.days_to_interview,
        "mock_scores": [m.overall_score for m in d.mock_history if m.overall_score is not None],
    }


class NarrativeOut(BaseModel):
    summary: str = Field(description="3-5 sentences: where the candidate stands and why")
    remaining_gaps: list[str] = Field(description="Most important gaps, most urgent first")
    plan_until_interview: list[str] = Field(description="3-5 concrete next steps")


async def write_narrative(
    ai: AIService, d: DashboardOut, v: Verdict, ctx: AICallContext
) -> dict[str, Any]:
    snap = metrics_snapshot(d)
    res = await ai.generate_structured(
        PURPOSE,
        [
            Message(
                role="system",
                content=(
                    "You are a career coach explaining an interview-readiness report. "
                    "The verdict and all numbers are FINAL (computed by the system): explain "
                    "them, do not change or dispute them, and do not promise interview "
                    "outcomes. Be specific and encouraging."
                ),
            ),
            Message(
                role="user",
                content=(
                    f"Target: {d.target_level or ''} {d.target_role or ''}. "
                    f"Verdict: {VERDICT_TEXT[v]}.\n"
                    f"Metrics (JSON): {snap}"
                ),
            ),
        ],
        NarrativeOut,
        ctx=ctx,
    )
    return {
        "summary": res.data.summary.strip()[:2000],
        "remaining_gaps": [g.strip()[:300] for g in res.data.remaining_gaps][:6],
        "plan_until_interview": [p.strip()[:300] for p in res.data.plan_until_interview][:6],
        "model": res.response.model,
    }


def markdown(d: DashboardOut, narrative: dict[str, Any] | None = None) -> str:
    r = d.readiness
    v = verdict(d)
    lines = [
        f"# Interview readiness report: {d.kit_title}",
        "",
        f"_Generated {d.as_of:%Y-%m-%d %H:%M} UTC · formula v{d.formula_version} · "
        "scores are AI-assisted estimates and do not guarantee interview outcomes._",
        "",
        f"## Verdict: {VERDICT_TEXT[v]}",
        "",
        f"- **Readiness:** {r.score:.0f}/100 (±{r.band:.0f}, {r.confidence} confidence, "
        f"{r.evaluations} evaluated answers)",
        f"- Components: mastery {r.mastery:.0%} · coverage {r.coverage:.0%} · "
        f"mock interviews {r.mock:.0%} · revision debt {r.debt:.0%}",
        f"- **Overall progress:** {d.overall_progress:.0f}% · questions attempted "
        f"{d.questions_attempted}/{d.questions_total}",
    ]
    if d.days_to_interview is not None:
        lines.append(f"- Interview in **{d.days_to_interview} days** ({d.interview_date})")
    if narrative:
        lines += ["", "## Summary", "", narrative.get("summary", "")]
        if narrative.get("remaining_gaps"):
            lines += ["", "### Remaining gaps"] + [f"- {g}" for g in narrative["remaining_gaps"]]
        if narrative.get("plan_until_interview"):
            lines += ["", "### Plan"] + [f"- {p}" for p in narrative["plan_until_interview"]]
    lines += [
        "",
        "## Technologies",
        "",
        "| Technology | Progress | Mastery | Topics |",
        "|---|---|---|---|",
    ]
    for s in d.skills:
        lines.append(
            f"| {s.name} | {s.progress:.0f}% | "
            f"{'-' if s.mastery is None else f'{s.mastery:.0f}%'} | {s.topics} |"
        )
    lines += [
        "",
        "## Topics",
        "",
        "| Topic | Status | Mastery | Attempts (practice/mock) |",
        "|---|---|---|---|",
    ]
    for t in sorted(d.topics, key=lambda t: (t.skill_name, t.title)):
        lines.append(
            f"| {t.skill_name} · {t.title} | {t.status.replace('_', ' ')} | "
            f"{'-' if t.mastery is None else f'{t.mastery:.0f}%'} | "
            f"{t.practice_attempts}/{t.mock_attempts} |"
        )
    if d.next_actions:
        lines += ["", "## Next actions"] + [f"- **{a.title}**: {a.detail}" for a in d.next_actions]
    if d.mock_history:
        lines += ["", "## Mock interviews"] + [
            f"- {mk.created_at:%Y-%m-%d} {mk.interview_type.replace('_', ' ')}: "
            f"{'-' if mk.overall_score is None else f'{mk.overall_score:.0f}/100'} ({mk.status})"
            for mk in d.mock_history
        ]
    return "\n".join(lines) + "\n"
