import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { EvaluationT } from "@/lib/api/client";
import { formatElapsed } from "@/lib/format";
import { journeySteps } from "@/lib/progress/journey";

import { EvaluationCard, scoreTone } from "./evaluation-card";

const EVAL: EvaluationT = {
  id: "e1", rubric_key: "system_design", rubric_version: "v1", score: 62.5,
  criteria: [
    { key: "requirements", label: "Requirements", weight: 15, score: 4, justification: "Clarified scale." },
    { key: "tradeoffs", label: "Trade-offs", weight: 20, score: 1, justification: "No alternatives compared." },
  ],
  strengths: ["Clear structure"], missing_concepts: ["Caching layer"], improved_answer: "Use **Redis**.",
  next_step: "Practise trade-off discussions.", flags: ["instruction_like_text"], source: "ai",
  is_validated: false, model: "qwen3:8b", created_at: "",
};

describe("EvaluationCard", () => {
  it("shows the backend score, every criterion with justification, and labels it an estimate", () => {
    render(<EvaluationCard evaluation={EVAL} />);
    expect(screen.getByText("63")).toBeInTheDocument();
    expect(screen.getByText("AI estimate")).toBeInTheDocument();
    expect(screen.getByLabelText("4 out of 4")).toBeInTheDocument();
    expect(screen.getByText("No alternatives compared.")).toBeInTheDocument();
    expect(screen.getByText("Caching layer")).toBeInTheDocument();
    expect(screen.getByText(/looks like instructions to the AI/)).toBeInTheDocument();
    expect(screen.getByText("See an improved answer")).toBeInTheDocument();
  });

  it("labels auto-scored non-answers differently", () => {
    render(<EvaluationCard evaluation={{ ...EVAL, source: "auto", score: 0, flags: [] }} />);
    expect(screen.getByText("No answer given")).toBeInTheDocument();
  });
});

describe("helpers", () => {
  it("formats elapsed time and score tone", () => {
    expect(formatElapsed(0)).toBe("0:00");
    expect(formatElapsed(125)).toBe("2:05");
    expect(scoreTone(80)).toContain("emerald");
    expect(scoreTone(60)).toContain("amber");
    expect(scoreTone(10)).toContain("destructive");
  });

  it("marks the practice step done once the user has practised", () => {
    expect(journeySteps(true, true, true, false)[3].done).toBe(false);
    expect(journeySteps(true, true, true, true)[3].done).toBe(true);
  });
});
