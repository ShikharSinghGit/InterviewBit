import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { FeatureUsage } from "@/lib/api/account";

// vi.mock is hoisted: everything that needs next/navigation lives in this file.
const search = vi.hoisted(() => ({ value: "token=abcdefghijklmnopqrstuvwxyz123456" }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  usePathname: () => "/dashboard",
  useSearchParams: () => new URLSearchParams(search.value),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { AppShell } from "@/components/app-shell/app-shell";
import { ResetPasswordForm, VerifyEmail } from "@/components/auth/password-reset";

import { bindingWindow, PlanUsageCard } from "./plan-usage";

function wrap(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}
const json = (body: unknown, status = 200) => new Response(body === null ? null : JSON.stringify(body), {
  status, headers: { "content-type": "application/json" } });
const ME = { id: "u1", email: "a@example.com", display_name: "Ada Lovelace", role: "user", plan: "free",
  email_verified_at: null, created_at: "" };

afterEach(() => { vi.restoreAllMocks(); });

describe("plan usage", () => {
  it("picks the window closest to its limit", () => {
    const f: FeatureUsage = { feature: "mentor_messages", label: "mentor messages", windows: [
      { window: "minute", limit: 8, used: 1 }, { window: "day", limit: 300, used: 290 },
      { window: "month", limit: 3000, used: 400 }] };
    expect(bindingWindow(f)?.window).toBe("day");
    expect(bindingWindow({ ...f, windows: [{ window: "month", limit: null, used: 5 }] })).toBeNull();
  });

  it("shows plan, limits and AI calls by provider", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(json({
      plan: "free", plan_name: "Free", period_start: "2026-11-01T00:00:00Z", period_end: "2026-12-01T00:00:00Z",
      features: [{ feature: "mock_interviews", label: "mock interviews", windows: [
        { window: "day", limit: 10, used: 3 }, { window: "month", limit: 100, used: 12 }] }],
      providers: [{ provider: "ollama", locality: "local", calls: 42, failed: 1, tokens_in: 0, tokens_out: 0, est_cost_usd: "0" }],
    }));
    wrap(<PlanUsageCard />);
    expect(await screen.findByText("Free")).toBeInTheDocument();
    expect(screen.getByText("3 / 10 per day")).toBeInTheDocument();
    expect(screen.getByText("12 / 100 this month")).toBeInTheDocument();
    expect(screen.getByText("42 (1 failed)")).toBeInTheDocument();
  });
});

describe("emailed links", () => {
  it("reset form removes the token from the address bar and checks the passwords", async () => {
    const replaceState = vi.spyOn(window.history, "replaceState");
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(json(null, 204));
    wrap(<ResetPasswordForm />);
    expect(replaceState).toHaveBeenCalled();
    await userEvent.type(screen.getByLabelText("New password"), "a-long-password");
    await userEvent.type(screen.getByLabelText("Repeat new password"), "a-different-one");
    expect(screen.getByText(/don.t match/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Set new password" })).toBeDisabled();
    await userEvent.clear(screen.getByLabelText("Repeat new password"));
    await userEvent.type(screen.getByLabelText("Repeat new password"), "a-long-password");
    await userEvent.click(screen.getByRole("button", { name: "Set new password" }));
    expect(await screen.findByText(/signed out everywhere/)).toBeInTheDocument();
    const [, init] = fetchSpy.mock.calls[0] as [Request | string, RequestInit | undefined];
    const req = fetchSpy.mock.calls[0][0] as Request;
    const body = init?.body ?? (await req.clone().text());
    expect(JSON.parse(String(body))).toEqual({ token: "abcdefghijklmnopqrstuvwxyz123456", password: "a-long-password" });
  });

  it("verify page confirms exactly once", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(json({ ...ME, email_verified_at: "2026-11-29T00:00:00Z" }));
    wrap(<VerifyEmail />);
    expect(await screen.findByText(/is verified/)).toBeInTheDocument();
    expect(fetchSpy).toHaveBeenCalledTimes(1);
  });
});

describe("app shell", () => {
  it("shows the verify banner and hides the admin link for regular users", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(json(ME));
    wrap(<AppShell><p>page</p></AppShell>);
    expect(await screen.findByText(/Please verify your email/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Admin" })).toBeNull();
  });

  it("shows the admin link to admins with a verified email", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(json({ ...ME, role: "admin", email_verified_at: "2026-11-29T00:00:00Z" }));
    wrap(<AppShell><p>page</p></AppShell>);
    await waitFor(() => expect(screen.getAllByRole("link", { name: "Admin" }).length).toBeGreaterThan(0));
    expect(screen.queryByText(/Please verify your email/)).toBeNull();
  });
});
