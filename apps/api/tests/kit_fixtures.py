"""Scripted AI output for kit generation tests (routes by requested schema)."""

from __future__ import annotations

import json
from typing import Any

from app.ai.types import LLMRequest

PLAN = {
    "skills": [
        {"name": "React", "kind": "technical", "priority": "high", "rationale": "Core of the role"},
        {"name": "ReactJS", "kind": "technical", "priority": "low", "rationale": "duplicate alias"},
        {
            "name": "FastAPI",
            "kind": "technical",
            "priority": "medium",
            "rationale": "Backend focus",
        },
        # no behavioral / system_design: the backend must add them for a senior target
    ]
}


def content_for(area: str) -> dict[str, Any]:
    topics = [
        {
            "title": f"{area} fundamentals",
            "description": f"Core {area} concepts.",
            "priority": "high",
            "est_minutes": 5,  # below the 15 min floor → clamped
            "questions": [
                {
                    "prompt": f"Explain the core idea of {area}.",
                    "qtype": "conceptual",
                    "difficulty": "easy",
                    "key_points": ["definition", "trade-offs"],
                },
                {
                    "prompt": f"Write a small {area} example.",
                    "qtype": "coding",
                    "difficulty": "medium",
                    "key_points": ["correctness"],
                },
            ],
        },
        {
            "title": f"{area} fundamentals",
            "description": "duplicate title",
            "priority": "low",
            "est_minutes": 30,
            "questions": [],
        },
        {
            "title": f"Advanced {area}",
            "description": f"Deeper {area} topics.",
            "priority": "medium",
            "est_minutes": 999,  # above the 240 cap → clamped
            "questions": [
                {
                    "prompt": f"What are advanced {area} pitfalls?",
                    "qtype": "conceptual",
                    "difficulty": "hard",
                    "key_points": ["pitfalls"],
                }
            ],
        },
    ]
    return {"topics": topics}


def scripted_kit(request: LLMRequest) -> str:
    title = (request.json_schema or {}).get("title")
    if title == "SkillPlanOut":
        return json.dumps(PLAN)
    if title == "SkillContentOut":
        text = request.messages[-2].content if len(request.messages) > 1 else ""
        area = (
            text.split("Area to prepare: ", 1)[-1].split(" (", 1)[0]
            if "Area to prepare" in text
            else "Area"
        )
        return json.dumps(content_for(area))
    return json.dumps({"ok": True})
