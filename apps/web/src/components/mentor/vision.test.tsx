import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Conversation } from "@/lib/api/client";

import { Chat } from "./chat";
import { Markdown } from "./markdown";

// vi.mock is hoisted: keep mermaid-mocked tests in their own file.
const mermaid = vi.hoisted(() => ({
  initialize: vi.fn(),
  parse: vi.fn(async (code: string) => !code.includes("broken")),
  render: vi.fn(async () => ({ svg: '<svg data-testid="diagram"><text>A to B</text></svg>' })),
}));
vi.mock("mermaid", () => ({ default: mermaid }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() } }));

function wrap(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), {
  status, headers: { "content-type": "application/json" } });

afterEach(() => { vi.restoreAllMocks(); });

describe("Mermaid in Markdown", () => {
  it("renders a mermaid block as a strict-mode diagram and keeps the source", async () => {
    const { container } = render(<Markdown>{"Here:\n\n```mermaid\nflowchart LR\n  A --> B\n```"}</Markdown>);
    expect(await screen.findByTestId("diagram", {}, { timeout: 2000 })).toBeInTheDocument();
    expect(mermaid.initialize).toHaveBeenCalledWith(expect.objectContaining({ securityLevel: "strict", startOnLoad: false }));
    expect(mermaid.render).toHaveBeenCalledWith(expect.any(String), "flowchart LR\n  A --> B");
    expect(screen.getByText("Diagram source")).toBeInTheDocument();
    expect(container.querySelectorAll("pre")).toHaveLength(1); // only inside <details>
  });

  it("falls back to the source when the diagram is invalid", async () => {
    render(<Markdown>{"```mermaid\nbroken graph\n```"}</Markdown>);
    expect(await screen.findByText(/couldn.t be drawn/, {}, { timeout: 2000 })).toBeInTheDocument();
    expect(screen.getByText("broken graph")).toBeInTheDocument();
  });
});

describe("Chat image attachments", () => {
  beforeEach(() => {
    URL.createObjectURL = vi.fn(() => "blob:preview");
    URL.revokeObjectURL = vi.fn();
  });

  it("uploads the image, then sends its id with the message", async () => {
    const calls: { url: string; init?: RequestInit }[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      calls.push({ url, init });
      if (url.endsWith("/attachments")) return json({ id: "img1", mime: "image/png", width: 10, height: 10, size_bytes: 99 }, 201);
      const body = 'event: user\ndata: {"id":"u1"}\n\nevent: token\ndata: {"text":"A diagram."}\n\nevent: done\ndata: {"id":"a1","provider":"ollama","model":"qwen2.5vl:7b"}\n\n';
      if (url.endsWith("/messages")) return new Response(body, { status: 200, headers: { "content-type": "text/event-stream" } });
      return json({ id: "c1", title: "t", topic_id: null, topic_title: null, created_at: "", updated_at: "", messages: [] });
    });
    const conv: Conversation = { id: "c1", title: "t", topic_id: null, topic_title: null, created_at: "", updated_at: "", messages: [] };
    wrap(<Chat conversation={conv} />);
    const file = new File([new Uint8Array([137, 80, 78, 71])], "diagram.png", { type: "image/png" });
    await userEvent.upload(screen.getByTestId("mentor-image-input"), file);
    expect(await screen.findByAltText("Image to send")).toBeInTheDocument();
    expect(screen.getByText(/local/, { selector: "strong" })).toBeInTheDocument();

    await userEvent.type(screen.getByLabelText("Message the mentor"), "What is this?");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/messages"))).toBe(true));
    const sent = calls.find((c) => c.url.endsWith("/messages"))!;
    expect(JSON.parse(String(sent.init?.body))).toEqual({ content: "What is this?", image_id: "img1" });
    expect(screen.queryByAltText("Image to send")).toBeNull(); // cleared after sending
  });

  it("rejects unsupported files without uploading", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    const conv: Conversation = { id: "c1", title: "t", topic_id: null, topic_title: null, created_at: "", updated_at: "", messages: [] };
    wrap(<Chat conversation={conv} />);
    const svg = new File(["<svg/>"], "x.svg", { type: "image/svg+xml" });
    await userEvent.upload(screen.getByTestId("mentor-image-input"), svg, { applyAccept: false });
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("shows images attached to saved messages", () => {
    const conv: Conversation = { id: "c1", title: "t", topic_id: null, topic_title: null, created_at: "", updated_at: "",
      messages: [{ id: "m1", role: "user", content: "Look", status: "complete", provider: null, model: null,
        created_at: "", attachment_id: "img9" }] };
    wrap(<Chat conversation={conv} />);
    expect(screen.getByAltText("Image you attached")).toHaveAttribute("src", "/api/v1/mentor/conversations/c1/attachments/img9");
  });
});
