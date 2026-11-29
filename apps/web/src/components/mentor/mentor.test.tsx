import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AIPrivacyCard } from "@/components/system/ai-privacy";
import type { Conversation } from "@/lib/api/client";
import { createSSEParser } from "@/lib/api/mentor";

import { Chat, ProviderBadge } from "./chat";
import { Markdown } from "./markdown";

vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() } }));

const CONV: Conversation = { id: "c1", title: "Generators", topic_id: null, topic_title: null,
  created_at: "", updated_at: "", messages: [] };

function wrap(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), {
  status, headers: { "content-type": "application/json" } });

afterEach(() => { vi.restoreAllMocks(); document.cookie = "ir_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT"; });

describe("SSE parser", () => {
  it("handles events split across arbitrary chunk boundaries", () => {
    const parse = createSSEParser();
    const raw = 'event: token\ndata: {"text":"Hel"}\n\nevent: token\ndata: {"text":"lo"}\n\nevent: done\ndata: {"id":"m1","provider":"ollama","model":"qwen3:8b"}\n\n';
    const events = [raw.slice(0, 10), raw.slice(10, 47), raw.slice(47)].flatMap(parse);
    expect(events.map((e) => e.event)).toEqual(["token", "token", "done"]);
    expect(events.filter((e) => e.event === "token").map((e) => (e.data as { text: string }).text).join("")).toBe("Hello");
  });
});

describe("Markdown", () => {
  it("renders formatting and code but never raw HTML from the model", () => {
    const { container } = render(<Markdown>{"**Bold** and `code`\n\n<script>alert(1)</script><img src=x onerror=alert(1)>\n\n```py\nprint(1)\n```"}</Markdown>);
    expect(container.querySelector("strong")?.textContent).toBe("Bold");
    expect(container.querySelector("pre code")?.textContent).toContain("print(1)");
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
  });

  it("opens links safely in a new tab", () => {
    render(<Markdown>{"[docs](https://example.com)"}</Markdown>);
    const link = screen.getByRole("link", { name: "docs" });
    expect(link).toHaveAttribute("target", "_blank");
    expect(link.getAttribute("rel")).toContain("noopener");
  });
});

describe("Chat", () => {
  it("streams the reply into the conversation as tokens arrive", async () => {
    document.cookie = "ir_csrf=tok";
    let push!: (s: string) => void;
    let close!: () => void;
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        const enc = new TextEncoder();
        push = (s) => controller.enqueue(enc.encode(s));
        close = () => controller.close();
      },
    });
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      if (typeof input === "string" && input.endsWith("/messages")) {
        return new Response(body, { status: 200, headers: { "content-type": "text/event-stream" } });
      }
      return json({ ...CONV, messages: [] });
    });
    wrap(<Chat conversation={CONV} />);
    await userEvent.type(screen.getByLabelText("Message the mentor"), "Explain generators{Enter}");

    const [url, init] = fetchSpy.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/v1/mentor/conversations/c1/messages");
    expect(JSON.parse(init.body as string)).toEqual({ content: "Explain generators" });
    expect((init.headers as Headers).get("X-CSRF-Token")).toBe("tok");

    push('event: user\ndata: {"id":"u1"}\n\nevent: token\ndata: {"text":"They yield "}\n\n');
    expect(await screen.findByText(/They yield/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Stop generating" })).toBeInTheDocument();
    push('event: token\ndata: {"text":"lazily."}\n\n');
    expect(await screen.findByText("They yield lazily.")).toBeInTheDocument();
    push('event: done\ndata: {"id":"m1","provider":"ollama","model":"qwen3:8b"}\n\n');
    close();
    await waitFor(() => expect(screen.getByRole("button", { name: "Send" })).toBeInTheDocument());
  });

  it("labels local vs cloud answers", () => {
    const { rerender } = render(<ProviderBadge provider="ollama" model="qwen3:8b" />);
    expect(screen.getByText(/local · qwen3:8b/)).toBeInTheDocument();
    rerender(<ProviderBadge provider="cloud" model="some-model" />);
    expect(screen.getByText(/cloud · some-model/)).toBeInTheDocument();
  });
});

describe("AI privacy settings", () => {
  function mockApi(saved: unknown[]) {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const req = input as Request;
      if (req.url.endsWith("/me/ai-preferences") && req.method === "PUT") {
        const b = await req.json();
        saved.push(b);
        return json({ ...b, consented_at: "now", consent_version: "v", eligible_purposes: ["mentor_chat", "kit_generation", "kit_modification"], local_only_purposes: ["resume_extraction"] });
      }
      if (req.url.endsWith("/me/ai-preferences")) {
        return json({ cloud_enabled: false, cloud_purposes: [], prefer_cloud: false, consented_at: null,
          consent_version: null, eligible_purposes: ["mentor_chat", "kit_generation", "kit_modification"],
          local_only_purposes: ["resume_extraction"] });
      }
      if (req.url.endsWith("/ai/health")) return json({ providers: [{ provider: "ollama", ok: true, detail: "", models: [] }], purposes: [] });
      return json({ days: 30, rows: [] });
    });
  }

  it("requires explicit consent and at least one feature before enabling cloud", async () => {
    const saved: unknown[] = [];
    mockApi(saved);
    wrap(<AIPrivacyCard />);
    await userEvent.click(await screen.findByRole("switch", { name: "Allow cloud AI processing" }));
    expect(screen.getByText(/Resume analysis: always local/)).toBeInTheDocument();
    const save = screen.getByRole("button", { name: "Save AI preferences" });
    expect(save).toBeDisabled();
    await userEvent.click(screen.getByRole("checkbox", { name: "AI mentor chat" }));
    expect(save).toBeDisabled(); // still no consent
    await userEvent.click(screen.getByRole("checkbox", { name: "I consent to cloud processing" }));
    await userEvent.click(save);
    await waitFor(() => expect(saved).toHaveLength(1));
    expect(saved[0]).toEqual({ cloud_enabled: true, cloud_purposes: ["mentor_chat"], prefer_cloud: false, consent: true });
  });
});
