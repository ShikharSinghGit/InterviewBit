import path from "node:path";

import { expect, test } from "@playwright/test";

/**
 * Real voice pipeline: Chromium's fake microphone plays a synthesised spoken answer →
 * Silero VAD (in the browser, self-hosted assets) detects speech → 16 kHz WAV upload →
 * mlx-whisper transcribes it → the text lands in the answer box → sent to the interviewer.
 */
test.use({
  permissions: ["microphone"],
  launchOptions: {
    args: [
      "--use-fake-ui-for-media-stream",
      "--use-fake-device-for-media-stream",
      `--use-file-for-fake-audio-capture=${path.join(__dirname, "fixtures", "spoken-answer.wav")}`,
      "--autoplay-policy=no-user-gesture-required",
    ],
  },
});

test("voice interview: spoken answer is transcribed, sent, recorded with consent", async ({ page, context }) => {
  test.setTimeout(12 * 60_000);
  const email = `e2e-voice-${Date.now()}@example.com`;
  await page.goto("/register");
  await page.getByLabel("Name").fill("Voice Tester");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("e2e-password-123");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL(/\/dashboard$/);
  const csrf = (await context.cookies()).find((c) => c.name === "ir_csrf")?.value ?? "";
  await page.request.put("/api/v1/goals/active", { headers: { "X-CSRF-Token": csrf },
    data: { target_role: "Backend Engineer", target_level: "mid", years_experience: 3 } });

  // Settings shows the local voice engines as ready.
  await page.goto("/settings");
  await expect(page.getByText("Voice engine")).toBeVisible();
  await expect(page.getByText(/Speech-to-text:.*mlx_whisper/)).toBeVisible();

  // Start a 1-question coding interview in voice mode, recording with explicit consent.
  await page.goto("/interview");
  await page.getByLabel("Type").selectOption("coding");
  await page.getByLabel("Questions").selectOption("2");
  await page.getByLabel("Follow-ups per question").selectOption("0");
  await page.getByRole("switch", { name: "Voice interview" }).click();
  await page.getByText("Save recordings of my spoken answers").click();
  await expect(page.getByRole("button", { name: "Start interview" })).toBeDisabled(); // needs consent
  await page.getByRole("checkbox", { name: "I consent to recording" }).check();
  await page.getByRole("button", { name: "Start interview" }).click();

  const answer = page.getByLabel("Your answer to the interviewer");
  await expect(answer).toBeVisible({ timeout: 5 * 60_000 });
  await expect(page.getByRole("group", { name: "Voice controls" })).toBeVisible();
  // Listening starts after the question is read aloud; start explicitly in case autoplay lags.
  const startBtn = page.getByRole("button", { name: "Start speaking" });
  if (await startBtn.isVisible()) await startBtn.click();
  await expect(answer).toHaveValue(/hash ?map/i, { timeout: 3 * 60_000 });
  await page.getByRole("button", { name: "Pause listening" }).click().catch(() => {});

  await page.getByRole("button", { name: "Answer", exact: true }).click();
  await expect(answer).toBeVisible({ timeout: 5 * 60_000 }); // second question
  page.once("dialog", (d) => void d.accept());
  await page.getByRole("button", { name: "End interview" }).click();

  await expect(page.getByText("Your recorded answers")).toBeVisible({ timeout: 8 * 60_000 });
  await expect(page.locator("audio").first()).toBeVisible();
  const download = page.waitForEvent("download");
  await page.getByRole("link", { name: "Transcript (.md)" }).click();
  expect((await download).suggestedFilename()).toMatch(/^interview-\d{8}\.md$/);

  // Clean up: delete the account (removes recordings too).
  await page.goto("/settings");
  await page.getByRole("button", { name: "Delete my account…" }).click();
  await page.getByLabel("Confirm with your password").fill("e2e-password-123");
  await page.getByRole("button", { name: "Permanently delete" }).click();
  await expect(page).toHaveURL(/\/$/);
});
