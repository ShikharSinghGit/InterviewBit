import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { ProgressDashboard, TopicProgressRow } from "@/lib/api/client";

import { LineTrend, SkillBars } from "./charts";
import { NextActions, ReadinessCard, StatusBadge, TopicList } from "./widgets";

const topic = (o: Partial<TopicProgressRow> = {}): TopicProgressRow => ({
  topic_id: "t1", title: "Hooks", skill_id: "s1", skill_name: "React", priority: "high",
  mandatory: true, status: "needs_revision", reasons: ["revision was due on 2026-11-20"],
  mastery: 42, practice_attempts: 2, mock_attempts: 0, last_score: 40, last_practiced: null,
  revision_due: "2026-11-20", revision_overdue: true, content_changed: false,
  questions_total: 2, questions_attempted: 1, ...o,
});

const D = {
  readiness: { score: 61.2, mastery: 0.6, coverage: 0.75, mock: 0.7, debt: 0, confidence: "low",
    band: 15, evaluations: 3, formula_version: 1 },
  next_actions: [
    { kind: "revise", title: "Revise Hooks", detail: "Revision was due.", topic_id: "t1" },
    { kind: "mock", title: "Take a mock interview", detail: "Test yourself.", topic_id: null },
  ],
} as unknown as ProgressDashboard;

describe("progress widgets", () => {
  it("status is conveyed by icon + text, never colour alone", () => {
    render(<StatusBadge status="needs_revision" />);
    expect(screen.getByText("Needs revision")).toBeInTheDocument();
  });

  it("readiness shows score, band, components and the estimate disclaimer", () => {
    render(<ReadinessCard d={D} />);
    expect(screen.getByText("61")).toBeInTheDocument();
    expect(screen.getByText(/±15 · low confidence/)).toBeInTheDocument();
    expect(screen.getByText("75%")).toBeInTheDocument(); // coverage
    expect(screen.getByText(/doesn.t predict interview outcomes/)).toBeInTheDocument();
  });

  it("next actions deep-link to the right place", () => {
    render(<NextActions d={D} />);
    expect(screen.getByRole("link", { name: /Revise Hooks/ })).toHaveAttribute("href", "/practice?topic=t1");
    expect(screen.getByRole("link", { name: /Take a mock interview/ })).toHaveAttribute("href", "/interview");
  });

  it("revision list shows overdue dates", () => {
    render(<TopicList title="Revisions due" rows={[topic()]} show="due" empty="none" />);
    expect(screen.getByText("overdue since 2026-11-20")).toBeInTheDocument();
  });
});

describe("charts", () => {
  it("technology bars expose accessible values", () => {
    render(<SkillBars rows={[{ name: "React", progress: 62.4, mastery: 71 }]} />);
    expect(screen.getByRole("img", { name: "React: 62% progress" })).toBeInTheDocument();
    expect(screen.getByText("62% progress · 71% mastery")).toBeInTheDocument();
  });

  it("every chart has a table view and an empty state", async () => {
    const { rerender } = render(<LineTrend label="Readiness" points={[
      { date: "2026-11-01", value: null }, { date: "2026-11-08", value: 42.4 }]} />);
    await userEvent.click(screen.getByText("Show as table"));
    const table = screen.getByRole("table");
    expect(within(table).getByText("42")).toBeInTheDocument();
    expect(within(table).queryByText("No data")).toBeNull(); // null days are omitted
    rerender(<LineTrend label="Readiness" points={[{ date: "2026-11-01", value: null }]} />);
    expect(screen.getByText("No data yet")).toBeInTheDocument();
  });
});
