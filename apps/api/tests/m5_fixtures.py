"""Scripted model for practice/interview tests: routes by the requested schema title."""

from __future__ import annotations

import json
from typing import Any

from app.ai.types import LLMRequest
from app.modules.practice.rubrics import RUBRICS
from tests.kit_fixtures import scripted_kit


def criteria_json(points: int, rubric_key: str = "conceptual") -> dict[str, Any]:
    out: dict[str, Any] = {
        c.key: {"score": points, "justification": f"{c.label} ok"}
        for c in RUBRICS[rubric_key].criteria
    }
    return out | {
        "strengths": ["Clear"],
        "missing_concepts": ["Edge cases"],
        "improved_answer": "A better answer.",
        "next_step": "Practise edge cases.",
        "score": 100,
    }  # a model-provided "score" must be ignored by the backend


class M5Script:
    def __init__(self) -> None:
        self.points = 3
        self.assessments: list[dict[str, Any]] = []
        self.calls: list[str] = []

    def __call__(self, request: LLMRequest) -> str:
        title = str((request.json_schema or {}).get("title", ""))
        self.calls.append(title)
        if title.endswith("Evaluation"):
            key = {
                "Conceptual": "conceptual",
                "Coding": "coding",
                "SystemDesign": "system_design",
                "Behavioral": "behavioral",
                "Practical": "practical",
            }[title.removesuffix("Evaluation")]
            return json.dumps(criteria_json(self.points, key))
        if title == "AssessOut":
            return json.dumps(
                self.assessments.pop(0)
                if self.assessments
                else {"coverage": "strong", "followup_needed": False, "followup_question": ""}
            )
        if title == "GeneratedQuestion":
            return json.dumps(
                {
                    "question": "Generated: explain caching strategies.",
                    "key_points": ["TTL", "invalidation"],
                }
            )
        if title == "ClarifyOut":
            return json.dumps({"reply": "I mean at the HTTP layer."})
        if title == "NarrativeOut":
            return json.dumps(
                {
                    "summary": "You are making steady progress.",
                    "remaining_gaps": ["System design depth"],
                    "plan_until_interview": ["Practise two design questions"],
                }
            )
        if title == "SessionSummaryOut":
            return json.dumps(
                {
                    "summary": "Solid basics.",
                    "strengths": ["Clarity"],
                    "improvements": ["Depth"],
                    "recommendation": "Practise depth.",
                }
            )
        return scripted_kit(request)
