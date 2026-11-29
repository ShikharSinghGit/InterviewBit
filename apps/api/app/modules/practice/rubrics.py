"""Versioned scoring rubrics (code-defined, so they're reviewed, tested and diffable).

Each evaluation stores `rubric_key` + `rubric_version` + the weights used, so historical scores
stay explainable even after a rubric changes. The model scores each criterion 0-4 with anchors
below; the BACKEND turns that into a 0-100 score using the weights.
"""

from __future__ import annotations

from dataclasses import dataclass

ANCHORS = (
    "0 = missing or wrong; 1 = major gaps or errors; 2 = partially correct, basic; "
    "3 = correct and reasonably complete; 4 = excellent, precise, interview-ready"
)


@dataclass(frozen=True)
class Criterion:
    key: str
    label: str
    weight: int
    guide: str


@dataclass(frozen=True)
class Rubric:
    key: str
    version: str
    criteria: tuple[Criterion, ...]

    def score(self, points: dict[str, int]) -> float:
        """Weighted 0-100 score from 0-4 criterion points (backend-owned arithmetic)."""
        total = sum(c.weight for c in self.criteria)
        raw = sum(c.weight * max(0, min(4, points[c.key])) / 4 for c in self.criteria)
        return round(100 * raw / total, 1)


RUBRICS: dict[str, Rubric] = {
    r.key: r
    for r in (
        Rubric(
            "conceptual",
            "v1",
            (
                Criterion("accuracy", "Technical accuracy", 35, "Are the statements correct?"),
                Criterion("depth", "Depth of understanding", 25, "Explains why/how, not just what"),
                Criterion("completeness", "Completeness", 20, "Covers the key points"),
                Criterion("examples", "Practical examples", 10, "Concrete, relevant examples"),
                Criterion("clarity", "Clarity", 10, "Structured, easy to follow"),
            ),
        ),
        Rubric(
            "coding",
            "v1",
            (
                Criterion("correctness", "Correctness", 35, "Solves the problem as stated"),
                Criterion("edge_cases", "Edge cases", 20, "Handles empty/invalid/boundary input"),
                Criterion("complexity", "Complexity", 15, "Reasonable time/space, can state Big-O"),
                Criterion("code_quality", "Code quality", 15, "Readable, idiomatic, well named"),
                Criterion("explanation", "Explanation", 15, "Explains approach and trade-offs"),
            ),
        ),
        Rubric(
            "system_design",
            "v1",
            (
                Criterion(
                    "requirements", "Requirements", 15, "Clarifies functional/non-functional needs"
                ),
                Criterion(
                    "high_level_design", "High-level design", 20, "Sensible components and flows"
                ),
                Criterion("tradeoffs", "Trade-offs", 20, "Compares options and justifies choices"),
                Criterion(
                    "scalability", "Scalability & reliability", 20, "Load, failure, consistency"
                ),
                Criterion(
                    "data_model", "Data model", 15, "Storage choices, schema, access patterns"
                ),
                Criterion("communication", "Communication", 10, "Clear, structured walkthrough"),
            ),
        ),
        Rubric(
            "behavioral",
            "v1",
            (
                Criterion(
                    "star_structure", "STAR structure", 25, "Situation, Task, Action, Result"
                ),
                Criterion(
                    "ownership", "Ownership", 25, "Clear personal contribution ('I', not 'we')"
                ),
                Criterion("impact", "Impact", 20, "Concrete outcomes, ideally measurable"),
                Criterion("reflection", "Reflection", 15, "Lessons learned, what they'd change"),
                Criterion("communication", "Communication", 15, "Concise and engaging"),
            ),
        ),
        Rubric(
            "practical",
            "v1",
            (
                Criterion("correctness", "Correctness", 30, "Would this work in practice?"),
                Criterion(
                    "practical_application", "Practical application", 30, "Real-world judgement"
                ),
                Criterion("completeness", "Completeness", 20, "Covers the important steps"),
                Criterion("clarity", "Clarity", 20, "Clear and well organised"),
            ),
        ),
    )
}

QTYPE_TO_RUBRIC = {
    "conceptual": "conceptual",
    "coding": "coding",
    "system_design": "system_design",
    "behavioral": "behavioral",
    "practical": "practical",
}


def rubric_for(qtype: str) -> Rubric:
    return RUBRICS[QTYPE_TO_RUBRIC.get(qtype, "conceptual")]
