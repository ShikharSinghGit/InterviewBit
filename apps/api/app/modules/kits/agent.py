"""Kit-change agent (LangGraph) — the 2nd of the two approved agents (ADR-0001 #4).

    START → interpret ─┬─(deterministic mode)──────────────► expand
                       └─► validate ─┬─ errors, attempts<2 ─► interpret (repair, with errors)
                                     └─────────────────────► expand → finalise ─┬─ nothing ─► END
                                                                                └► await_approval
    await_approval: interrupt() ⏸ (graph state checkpointed in Postgres; process may exit)
    resume(Command) → decide: apply selected changes as ONE new kit version, or reject → END

Bounds: ≤2 interpret attempts, ≤4 content-expansion LLM calls, recursion_limit, per-call
timeouts (config/ai.yaml). Tools: none. The model only fills typed schemas; every write is
done by backend code after explicit user approval.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, TypedDict

import structlog
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from langgraph.types import interrupt
from pydantic import BaseModel, TypeAdapter
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.ai.service import AIService
from app.ai.types import AICallContext, Message
from app.core.errors import AppError
from app.modules.goals.models import TargetGoal
from app.modules.kits import ops as kit_ops
from app.modules.kits import schemas as s
from app.modules.kits.generation import GenQuestion, Limits, SkillContentOut, normalise_topics
from app.modules.kits.models import KitChangeProposal, PrepKit
from app.modules.kits.proposal_plan import (
    ChangePlanOut,
    Expansion,
    PlannedChange,
    ResolvedChange,
    build_changes,
    build_handles,
    validate_plan,
)

log = structlog.get_logger(__name__)

PURPOSE = "kit_modification"
PROMPT_VERSION = "kit-change/v1"
MAX_INTERPRET_ATTEMPTS = 2
MAX_EXPAND_CALLS = 4
RECURSION_LIMIT = 15

ProgressFn = Callable[[int, str], Awaitable[None]]


async def _no_progress(_: int, __: str) -> None:
    return None


@dataclass
class AgentContext:
    """Runtime dependencies (NOT checkpointed): DB, AI, identity."""

    session_factory: async_sessionmaker[AsyncSession]
    ai: AIService
    user_id: uuid.UUID
    kit_id: uuid.UUID
    job_id: uuid.UUID | None = None
    ip: str | None = None
    progress: ProgressFn = _no_progress
    # Resolved from the user's AI preferences (cloud consent/opt-in) by the caller.
    call_ctx: AICallContext | None = None


class AgentState(TypedDict, total=False):
    proposal_id: str
    mode: str
    request: str
    scope: dict[str, Any]
    attempts: int
    plan: list[dict[str, Any]]
    errors: list[str]
    understanding: str
    message: str
    feasible: bool
    resolved: list[dict[str, Any]]
    changes: list[dict[str, Any]]
    decision: dict[str, Any]
    outcome: str


class QuestionsOut(BaseModel):
    questions: list[GenQuestion]


SYSTEM = (
    "You help a candidate adjust their interview preparation kit. You can ONLY propose changes "
    "using the allowed actions, and you refer to existing items ONLY by their handles (S1, S1.T2) "
    "exactly as listed. Never invent handles. Keep changes minimal and directly tied to the "
    "request. If the request is unclear, unrelated to interview preparation, or impossible, set "
    "feasible=false, propose no changes, and explain briefly in message_to_user."
)

ACTIONS_HELP = """Allowed actions (fields):
- add_skill(name, priority, focus, count=topics to create)
- remove_skill(target=S#)
- set_skill_priority(target=S#, priority) / set_skill_optional(target=S#, optional)
- add_topics(target=S#, focus, count 1-5)
- remove_topic(target=S#.T#)
- set_topic_priority(target=S#.T#, priority) / set_topic_optional(target=S#.T#, optional)
- set_topic_minutes(target=S#.T#, minutes)
- add_questions(target=S#.T# or S#, focus, count 1-5, qtype)
- set_duration(days)
Every change needs a one-sentence reason."""


def _ai_ctx(ctx: AgentContext) -> AICallContext:
    # Default (no preferences resolved) is local-only.
    return ctx.call_ctx or AICallContext(user_id=ctx.user_id, job_id=ctx.job_id)


async def _load(db: AsyncSession, ctx: AgentContext) -> tuple[PrepKit, kit_ops.KitRows]:
    kit = await db.scalar(
        select(PrepKit).where(PrepKit.id == ctx.kit_id, PrepKit.user_id == ctx.user_id)
    )
    if kit is None:
        raise AppError("Kit not found")
    return kit, await kit_ops.load_rows(db, kit.id)


async def _goal_line(db: AsyncSession, kit: PrepKit) -> tuple[str, bool]:
    goal = await db.get(TargetGoal, kit.goal_id) if kit.goal_id else None
    if goal is None:
        return "", False
    days = ""
    if goal.interview_date:
        days = f" Interview in {(goal.interview_date - datetime.now(UTC).date()).days} days."
    return (
        f"Target: {goal.target_level} {goal.target_role}.{days} {goal.hours_per_week or 6} h/week."
    ), goal.interview_date is not None


# --------------------------------------------------------------------------- nodes


async def interpret(state: AgentState, runtime: Runtime[AgentContext]) -> AgentState:
    ctx = runtime.context
    attempts = state.get("attempts", 0) + 1
    async with ctx.session_factory() as db:
        kit, rows = await _load(db, ctx)
        goal_line, _ = await _goal_line(db, kit)
        mode, scope = state["mode"], state.get("scope", {})

        if mode == "regenerate_skill":
            sid = uuid.UUID(scope["kit_skill_id"])
            sk = rows.skills.get(sid)
            if sk is None or sk.deleted_at is not None:
                raise AppError("That technology no longer exists in your kit")
            n = max(2, min(7, len(rows.live_topics(sid))))
            resolved = ResolvedChange(
                "replace_topics",
                state.get("request") or f"Fresh set of topics for {sk.name}",
                skill_id=sid,
                focus=scope.get("instructions"),
                count=n,
            )
            return {
                "attempts": attempts,
                "resolved": [resolved.to_dict()],
                "feasible": True,
                "understanding": f"Regenerate the topics for {sk.name}",
                "message": "",
            }
        if mode == "more_questions":
            tid = uuid.UUID(scope["topic_id"])
            t = rows.topics.get(tid)
            if t is None or t.deleted_at is not None:
                raise AppError("That topic no longer exists in your kit")
            resolved = ResolvedChange(
                "add_questions",
                state.get("request") or "More practice",
                topic_ids=[tid],
                count=3,
                focus=scope.get("instructions"),
            )
            return {
                "attempts": attempts,
                "resolved": [resolved.to_dict()],
                "feasible": True,
                "understanding": f"Add practice questions for {t.title}",
                "message": "",
            }

        handles = build_handles(rows, duration_days=kit.duration_days, extra=goal_line)
    await ctx.progress(10 + 10 * (attempts - 1), "Understanding your request")
    messages = [
        Message(role="system", content=SYSTEM),
        Message(
            role="user",
            content=(
                f"Current kit:\n{handles.listing}\n\n{ACTIONS_HELP}\n\n"
                f"<user_request>\n{state['request']}\n</user_request>"
            ),
        ),
    ]
    if state.get("errors"):
        messages.append(
            Message(
                role="user",
                content=(
                    "Your previous plan had problems:\n- "
                    + "\n- ".join(state["errors"][:8])
                    + "\nReturn a corrected plan using only listed handles."
                ),
            )
        )
    result = await ctx.ai.generate_structured(PURPOSE, messages, ChangePlanOut, ctx=_ai_ctx(ctx))
    plan = result.data
    return {
        "attempts": attempts,
        "plan": [c.model_dump() for c in plan.changes],
        "understanding": plan.understanding.strip()[:500],
        "message": plan.message_to_user.strip()[:1000],
        "feasible": plan.feasible,
        "errors": [],
    }


async def validate(state: AgentState, runtime: Runtime[AgentContext]) -> AgentState:
    ctx = runtime.context
    async with ctx.session_factory() as db:
        kit, rows = await _load(db, ctx)
        handles = build_handles(rows, duration_days=kit.duration_days)
    if not state.get("feasible", True):
        return {"resolved": [], "errors": []}
    plan = [PlannedChange.model_validate(c) for c in state.get("plan", [])]
    resolved, errors = validate_plan(plan, rows, handles)
    return {"resolved": [r.to_dict() for r in resolved], "errors": errors}


def after_interpret(state: AgentState) -> str:
    # Deterministic modes (regenerate a section, more questions) skip LLM-plan validation.
    return "validate" if state.get("mode") == "request" else "expand"


def after_validate(state: AgentState) -> str:
    if state.get("errors") and state.get("attempts", 0) < MAX_INTERPRET_ATTEMPTS:
        return "interpret"
    return "expand"


def _topics_prompt(
    context: str, skill: str, focus: str | None, count: int, existing: list[str]
) -> list[Message]:
    return [
        Message(role="system", content="You are a senior engineering interviewer and study coach."),
        Message(
            role="user",
            content=(
                f"{context}\nTechnology: {skill}.\n"
                + (f"Focus: {focus}.\n" if focus else "")
                + (f"Existing topics (do NOT repeat): {'; '.join(existing)}.\n" if existing else "")
                + f"Write exactly {count} new topics in learning order, each with a short "
                "description, priority, realistic study minutes and 2 interview questions "
                "with type, "
                "difficulty and the key points a strong answer must cover."
            ),
        ),
    ]


def _questions_prompt(
    context: str,
    topic: str,
    description: str | None,
    focus: str | None,
    qtype: str | None,
    count: int,
    existing: list[str],
) -> list[Message]:
    return [
        Message(role="system", content="You are a senior engineering interviewer."),
        Message(
            role="user",
            content=(
                f"{context}\nTopic: {topic}. {description or ''}\n"
                + (f"Focus: {focus}.\n" if focus else "")
                + (f"Prefer question type: {qtype}.\n" if qtype else "")
                + (
                    f"Existing questions (do NOT repeat): {' | '.join(existing)}\n"
                    if existing
                    else ""
                )
                + f"Write exactly {count} new interview questions with type, difficulty "
                "and the key "
                "points a strong answer must cover."
            ),
        ),
    ]


def _topic_dicts(topics: list[Any]) -> list[dict[str, Any]]:
    return [
        {
            "title": t.title,
            "description": t.description,
            "priority": t.priority,
            "est_minutes": t.est_minutes,
            "questions": [q.model_dump() for q in t.questions],
        }
        for t in topics
    ]


async def expand(state: AgentState, runtime: Runtime[AgentContext]) -> AgentState:
    """Generate content for add_* changes (bounded), then build preview + ops."""
    ctx = runtime.context
    resolved = [ResolvedChange.from_dict(d) for d in state.get("resolved", [])]
    expansion = Expansion()
    async with ctx.session_factory() as db:
        kit, rows = await _load(db, ctx)
        goal_line, has_date = await _goal_line(db, kit)
    calls = 0
    for i, r in enumerate(resolved):
        if r.action not in ("add_skill", "add_topics", "replace_topics", "add_questions"):
            continue
        if calls >= MAX_EXPAND_CALLS:
            break
        calls += 1
        await ctx.progress(30 + min(55, calls * 14), f"Writing content ({calls})")
        if r.action in ("add_skill", "add_topics", "replace_topics"):
            skill_name = r.name or rows.skills[r.skill_id].name  # type: ignore[index]
            existing = (
                []
                if r.action != "add_topics" or r.skill_id is None
                else [t.title for t in rows.live_topics(r.skill_id)]
            )
            res = await ctx.ai.generate_structured(
                PURPOSE,
                _topics_prompt(goal_line, skill_name, r.focus, r.count, existing),
                SkillContentOut,
                ctx=_ai_ctx(ctx),
            )
            topics = normalise_topics(
                res.data.topics, Limits(max_topics=r.count, questions_per_topic=2)
            )
            existing_lower = {e.lower() for e in existing}
            expansion.topics[i] = _topic_dicts(
                [t for t in topics if t.title.lower() not in existing_lower]
            )
        else:
            per_topic: dict[str, list[dict[str, Any]]] = {}
            n_each = r.count if len(r.topic_ids) == 1 else 1
            for tid in r.topic_ids:
                t = rows.topics[tid]
                existing_q = [q.prompt for q in rows.live_questions(tid)][:10]
                res_q = await ctx.ai.generate_structured(
                    PURPOSE,
                    _questions_prompt(
                        goal_line, t.title, t.description, r.focus, r.qtype, n_each, existing_q
                    ),
                    QuestionsOut,
                    ctx=_ai_ctx(ctx),
                )
                qs = [q for q in res_q.data.questions if len(q.prompt.strip()) >= 5][:n_each]
                per_topic[str(tid)] = [
                    {
                        "prompt": q.prompt.strip()[:2000],
                        "qtype": q.qtype,
                        "difficulty": q.difficulty,
                        "key_points": [k.strip()[:200] for k in q.key_points][:5],
                    }
                    for q in qs
                ]
                if len(r.topic_ids) > 1:
                    calls += 1
                    if calls >= MAX_EXPAND_CALLS:
                        break
            expansion.questions[i] = per_topic
    changes = build_changes(resolved, rows, expansion, interview_date_set=has_date)
    return {"changes": changes}


async def finalise(state: AgentState, runtime: Runtime[AgentContext]) -> AgentState:
    ctx = runtime.context
    changes = state.get("changes", [])
    status = "ready" if changes else "no_changes"
    message = state.get("message") or ""
    if not changes and not message:
        message = "I couldn't turn that request into concrete changes. Try being more specific."
    async with ctx.session_factory() as db:
        proposal = await db.get(KitChangeProposal, uuid.UUID(state["proposal_id"]))
        assert proposal is not None
        proposal.status, proposal.changes = status, changes
        proposal.understanding, proposal.message = state.get("understanding"), message
        await db.commit()
    return {"outcome": status}


def after_finalise(state: AgentState) -> str:
    return "await_approval" if state.get("outcome") == "ready" else END


async def await_approval(state: AgentState) -> AgentState:
    # Human-in-the-loop checkpoint. Must have no side effects: on resume this node re-runs and
    # interrupt() returns the value passed in Command(resume=...).
    decision = interrupt({"proposal_id": state["proposal_id"]})
    return {"decision": dict(decision)}


_OPS_ADAPTER: TypeAdapter[list[s.KitOp]] = TypeAdapter(list[s.KitOp])


async def decide(state: AgentState, runtime: Runtime[AgentContext]) -> AgentState:
    ctx = runtime.context
    decision = state.get("decision") or {}
    async with ctx.session_factory() as db:
        proposal = await db.scalar(
            select(KitChangeProposal)
            .where(
                KitChangeProposal.id == uuid.UUID(state["proposal_id"]),
                KitChangeProposal.user_id == ctx.user_id,
            )
            .with_for_update()
        )
        assert proposal is not None
        now = datetime.now(UTC)
        if decision.get("action") != "approve":
            proposal.status, proposal.decided_at = "rejected", now
            await db.commit()
            return {"outcome": "rejected"}
        kit = await db.get(PrepKit, proposal.kit_id)
        if (
            kit is None
            or kit.current_version != proposal.base_version
            or kit.status not in kit_ops.EDITABLE_STATUSES
        ):
            proposal.status, proposal.decided_at = "stale", now
            await db.commit()
            return {"outcome": "stale"}
        indexes = sorted(set(decision.get("indexes") or range(len(proposal.changes))))
        selected = [c for c in proposal.changes if c["index"] in indexes]
        ops_payload = [op for c in selected for op in c["ops"]]
        try:
            request = s.OpsRequest(
                expected_version=proposal.base_version,
                ops=_OPS_ADAPTER.validate_python(ops_payload),
                summary=f"AI: {proposal.understanding or proposal.request}"[:300],
            )
            kit, _ = await kit_ops.apply_ops(
                db,
                kit_id=kit.id,
                user_id=ctx.user_id,
                request=request,
                ip=ctx.ip,
                author="ai_proposal",
                commit=False,
            )
        except (AppError, ValueError) as exc:
            await db.rollback()
            failed = await db.get(KitChangeProposal, proposal.id)
            assert failed is not None
            failed.status = "failed"
            failed.error = (exc.detail if isinstance(exc, AppError) else str(exc))[:500]
            failed.decided_at = now
            await db.commit()
            return {"outcome": "failed"}
        proposal.status, proposal.applied_indexes = "applied", indexes
        proposal.applied_version, proposal.decided_at = kit.current_version, now
        await db.commit()
    return {"outcome": "applied"}


def build_graph(checkpointer: BaseCheckpointSaver[Any]) -> CompiledStateGraph[Any, Any, Any, Any]:
    g: StateGraph[Any, Any, Any, Any] = StateGraph(AgentState, context_schema=AgentContext)
    g.add_node("interpret", interpret)
    g.add_node("validate", validate)
    g.add_node("expand", expand)
    g.add_node("finalise", finalise)
    g.add_node("await_approval", await_approval)
    g.add_node("decide", decide)
    g.add_edge(START, "interpret")
    g.add_conditional_edges("interpret", after_interpret, ["validate", "expand"])
    g.add_conditional_edges("validate", after_validate, ["interpret", "expand"])
    g.add_edge("expand", "finalise")
    g.add_conditional_edges("finalise", after_finalise, ["await_approval", END])
    g.add_edge("await_approval", "decide")
    g.add_edge("decide", END)
    return g.compile(checkpointer=checkpointer)


def thread_config(proposal_id: uuid.UUID | str) -> dict[str, Any]:
    return {"configurable": {"thread_id": str(proposal_id)}, "recursion_limit": RECURSION_LIMIT}
