import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

// ---------------------------------------------------------------- voice panel

const voiceInput = vi.hoisted(() => ({
  start: vi.fn(), stop: vi.fn(), state: "idle", listening: false, error: null as string | null,
  onSpeechStart: undefined as undefined | (() => void),
}));
vi.mock("@/lib/voice/use-voice-input", () => ({
  useVoiceInput: (opts: { onSpeechStart?: () => void }) => {
    voiceInput.onSpeechStart = opts.onSpeechStart;
    return voiceInput;
  },
}));
const spoken = vi.hoisted(() => ({ texts: [] as string[], stops: 0 }));
vi.mock("@/lib/voice/player", async (orig) => {
  const actual = await orig<typeof import("@/lib/voice/player")>();
  class MockPlayer {
    constructor(private cb: (s: boolean) => void = () => {}) {}
    async speak(text: string) { spoken.texts.push(text); this.cb(true); this.cb(false); }
    stop() { spoken.stops += 1; }
  }
  return { ...actual, SpeechPlayer: MockPlayer };
});

describe("VoicePanel", () => {
  it("speaks each new interviewer turn once and stops playback when the candidate talks", async () => {
    const { VoicePanel } = await import("@/components/interview/voice-panel");
    spoken.texts = [];
    const props = { sessionId: "s1", language: "en" as const, waiting: true, onTranscript: vi.fn() };
    const { rerender } = render(<VoicePanel {...props} interviewerText={{ key: "1", text: "What is a closure?" }} />);
    await waitFor(() => expect(spoken.texts).toEqual(["What is a closure?"]));
    rerender(<VoicePanel {...props} interviewerText={{ key: "1", text: "What is a closure?" }} />);
    expect(spoken.texts).toHaveLength(1); // same turn: not repeated automatically
    await userEvent.click(screen.getByRole("button", { name: /Repeat question/ }));
    expect(spoken.texts).toHaveLength(2);
    const before = spoken.stops;
    act(() => voiceInput.onSpeechStart?.());
    expect(spoken.stops).toBe(before + 1);
    rerender(<VoicePanel {...props} interviewerText={{ key: "2", text: "And a follow-up?" }} />);
    await waitFor(() => expect(spoken.texts.at(-1)).toBe("And a follow-up?"));
  });
});

// ---------------------------------------------------------------- app shell resilience

vi.mock("next/navigation", () => ({
  usePathname: () => "/interview",
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));

describe("AppShell", () => {
  it("keeps the page mounted when a background refresh of the user fails", async () => {
    const { AppShell } = await import("@/components/app-shell/app-shell");
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    qc.setQueryData(["auth", "me"], { id: "u", email: "a@b.co", display_name: "Ann", role: "user", created_at: "" });
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("fetch failed"));
    render(<QueryClientProvider client={qc}><AppShell><p>Interview in progress</p></AppShell></QueryClientProvider>);
    await act(async () => { await qc.invalidateQueries({ queryKey: ["auth", "me"] }); });
    expect(screen.getByText("Interview in progress")).toBeInTheDocument();
    expect(screen.queryByText(/Cannot reach the InterviewReady API/)).toBeNull();
  });
});
