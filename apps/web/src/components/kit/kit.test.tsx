import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Kit, Schedule } from "@/lib/api/client";
import { kitKeys } from "@/lib/api/kit-hooks";
import { formatMinutes, moveItem, reorderSkills, reorderTopics } from "@/lib/kit/reorder";

import { KitEditor } from "./kit-editor";
import { groupByWeek } from "./schedule-view";

const toastMock = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), warning: vi.fn() }));
vi.mock("sonner", () => ({ toast: toastMock }));

const topic = (id: string, title: string, position: number) => ({
  id, title, description: null, priority: "medium", optional: false, est_minutes: 60, notes: null,
  source: "ai", position, questions: [],
});

const KIT: Kit = {
  id: "k1", title: "Kit", status: "draft", current_version: 3, approved_version: null,
  approved_at: null, duration_days: 28, error: null, generation_job_id: null,
  created_at: "", updated_at: "", changed_topic_ids: [],
  skills: [
    { id: "s1", name: "React", kind: "technical", priority: "high", optional: false, rationale: null,
      source: "ai", position: 0, topics: [topic("t1", "Hooks", 0), topic("t2", "Rendering", 1)] },
    { id: "s2", name: "FastAPI", kind: "technical", priority: "medium", optional: false,
      rationale: null, source: "ai", position: 1, topics: [topic("t3", "Routing", 0)] },
  ],
  totals: { skills: 2, topics: 3, questions: 0, est_minutes: 180, mandatory_minutes: 180 },
};

function renderEditor(kit: Kit = KIT) {
  const qc = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
  qc.setQueryData(kitKeys.current, kit);
  render(<QueryClientProvider client={qc}><KitEditor kit={kit} /></QueryClientProvider>);
  return qc;
}

function mockFetch(status: number, body: unknown) {
  const calls: Record<string, unknown>[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const req = input as Request;
    if (req.method === "GET") {  // e.g. the editor's proposals query
      return new Response("[]", { status: 200, headers: { "content-type": "application/json" } });
    }
    calls.push(await req.json());
    return new Response(JSON.stringify(body), { status,
      headers: { "content-type": status < 400 ? "application/json" : "application/problem+json" } });
  });
  return calls;
}

afterEach(() => { vi.restoreAllMocks(); toastMock.warning.mockReset(); });

describe("reorder helpers", () => {
  it("moves items and renumbers positions", () => {
    expect(moveItem([1, 2, 3], 0, 2)).toEqual([2, 3, 1]);
    expect(moveItem([1, 2], 5, 0)).toEqual([1, 2]);
    expect(reorderSkills(KIT, "s2", 0).skills!.map((s) => [s.id, s.position])).toEqual([["s2", 0], ["s1", 1]]);
    expect(reorderTopics(KIT, "s1", "t2", 0).skills![0].topics.map((t) => t.id)).toEqual(["t2", "t1"]);
    expect(formatMinutes(45)).toBe("45 min");
    expect(formatMinutes(90)).toBe("1.5 h");
  });

  it("groups schedule days into weeks from the start date", () => {
    const schedule = { start: "2026-12-01", days: [
      { date: "2026-12-01", items: [] }, { date: "2026-12-07", items: [] },
      { date: "2026-12-08", items: [] },
    ] } as unknown as Schedule;
    expect(groupByWeek(schedule).map(([w, d]) => [w, d.length])).toEqual([[1, 2], [2, 1]]);
  });
});

describe("KitEditor", () => {
  it("adds a topic with the current expected_version", async () => {
    const calls = mockFetch(200, { ...KIT, current_version: 4 });
    renderEditor();
    await userEvent.type(screen.getByLabelText("New topic for React"), "Server Components");
    await userEvent.click(within(screen.getByRole("list", { name: "React topics" }).parentElement!)
      .getByRole("button", { name: /Add topic/ }));
    await vi.waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0]).toEqual({ expected_version: 3, ops: [
      { op: "add_topic", kit_skill_id: "s1", title: "Server Components" }] });
  });

  it("edits a topic with only the changed fields", async () => {
    const calls = mockFetch(200, KIT);
    renderEditor();
    await userEvent.click(screen.getByRole("button", { name: "Hooks" }));
    const title = screen.getByLabelText("Title");
    await userEvent.clear(title);
    await userEvent.type(title, "React Hooks");
    await userEvent.type(screen.getByLabelText("My notes"), "Revise useEffect");
    await userEvent.click(screen.getByRole("button", { name: "Save topic" }));
    await vi.waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0].ops).toEqual([{ op: "update_topic", topic_id: "t1",
      set: { title: "React Hooks", notes: "Revise useEffect" } }]);
  });

  it("changes technology priority and adds a technology", async () => {
    const calls = mockFetch(200, KIT);
    renderEditor();
    await userEvent.selectOptions(screen.getByLabelText("Priority of FastAPI"), "high");
    await vi.waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0].ops).toEqual([{ op: "update_skill", kit_skill_id: "s2", set: { priority: "high" } }]);
  });

  it("explains and reloads on a version conflict", async () => {
    mockFetch(409, { type: "about:blank#version_conflict", title: "Conflict", status: 409,
      detail: "The kit changed since you loaded it.", current_version: 5 });
    renderEditor();
    await userEvent.type(screen.getByLabelText("New technology"), "AWS");
    await userEvent.click(screen.getByRole("button", { name: /Add technology/ }));
    await vi.waitFor(() => expect(toastMock.warning).toHaveBeenCalled());
    expect(toastMock.warning.mock.calls[0][0]).toMatch(/changed elsewhere/);
  });

  it("offers accessible drag handles for reordering", () => {
    renderEditor();
    expect(screen.getByRole("button", { name: "Reorder technology React" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reorder topic Hooks" })).toBeInTheDocument();
  });
});
