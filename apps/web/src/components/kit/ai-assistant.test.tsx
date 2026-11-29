import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { Kit, Proposal } from "@/lib/api/client";

import { impactLabels, ProposalReview } from "./ai-assistant";

vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() } }));

const impact = (o: Partial<Proposal["changes"][number]["impact"]> = {}) => ({
  topics_added: 0, topics_removed: 0, questions_added: 0, questions_removed: 0,
  affected_topic_ids: [], ...o,
});

const PROPOSAL: Proposal = {
  id: "p1", kit_id: "k1", base_version: 3, mode: "request", request: "Add AWS",
  status: "ready", is_stale: false, understanding: "Add AWS and shorten the plan", message: null,
  changes: [
    { index: 0, action: "add_skill", kind: "add", title: "Add technology: AWS", details: ["IAM", "S3"],
      reason: "Job needs AWS", impact: impact({ topics_added: 2, questions_added: 4 }) },
    { index: 1, action: "remove_skill", kind: "remove", title: "Remove technology: Angular",
      details: [], reason: "Not relevant", impact: impact({ topics_removed: 3, questions_removed: 6 }) },
  ],
  applied_indexes: [], applied_version: null, error: null, job_id: null,
  created_at: "", decided_at: null,
};
const KIT = { id: "k1", current_version: 3 } as Kit;

function renderReview(p: Proposal = PROPOSAL) {
  const qc = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
  return render(<QueryClientProvider client={qc}><ProposalReview proposal={p} kit={KIT} /></QueryClientProvider>);
}

function mockDecision() {
  const calls: { url: string; body: unknown }[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const req = input as Request;
    calls.push({ url: req.url, body: req.method === "POST" ? await req.json().catch(() => null) : null });
    return new Response(JSON.stringify({ proposal: { ...PROPOSAL, status: "applied", applied_indexes: [0], applied_version: 4 }, kit: null }),
      { status: 200, headers: { "content-type": "application/json" } });
  });
  return calls;
}

afterEach(() => vi.restoreAllMocks());

describe("impactLabels", () => {
  it("summarises additions and removals", () => {
    expect(impactLabels(PROPOSAL.changes[0].impact)).toEqual(["+2 topics", "+4 questions"]);
    expect(impactLabels(PROPOSAL.changes[1].impact)).toEqual(["−3 topics", "−6 questions"]);
  });
});

describe("ProposalReview", () => {
  it("shows every change with reason and impact, all selected by default", () => {
    renderReview();
    expect(screen.getByText("Add AWS and shorten the plan")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Add technology: AWS" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Remove technology: Angular" })).toBeChecked();
    expect(screen.getByText("Not relevant")).toBeInTheDocument();
    expect(screen.getByText("−3 topics")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Apply 2 selected changes" })).toBeEnabled();
  });

  it("applies only the changes the user keeps", async () => {
    const calls = mockDecision();
    renderReview();
    await userEvent.click(screen.getByRole("checkbox", { name: "Remove technology: Angular" }));
    await userEvent.click(screen.getByRole("button", { name: "Apply 1 selected change" }));
    await vi.waitFor(() => expect(calls.length).toBeGreaterThan(0));
    expect(calls[0].url).toMatch(/\/api\/v1\/proposals\/p1\/approve$/);
    expect(calls[0].body).toEqual({ change_indexes: [0] });
  });

  it("can reject the whole proposal", async () => {
    const calls = mockDecision();
    renderReview();
    await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    await vi.waitFor(() => expect(calls.length).toBeGreaterThan(0));
    expect(calls[0].url).toMatch(/\/reject$/);
  });

  it("blocks applying a stale proposal", () => {
    renderReview({ ...PROPOSAL, is_stale: true });
    expect(screen.getByText("This proposal is out of date")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Apply/ })).toBeDisabled();
  });

  it("disables apply when nothing is selected", async () => {
    renderReview();
    await userEvent.click(screen.getByRole("checkbox", { name: "Add technology: AWS" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Remove technology: Angular" }));
    expect(screen.getByRole("button", { name: /Apply 0/ })).toBeDisabled();
  });
});
