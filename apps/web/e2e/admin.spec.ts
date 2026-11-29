import { execFileSync } from "node:child_process";
import path from "node:path";

import { expect, type Page, test } from "@playwright/test";

/**
 * M9 on the real stack: plan usage, email verification banner, forgot-password, and an admin
 * created with the CLI (the only way) changing a plan, suspending, and the audit trail.
 */
const PASSWORD = "e2e-password-123";
const API_DIR = path.join(__dirname, "..", "..", "api");

async function registerUser(page: Page, email: string, name: string) {
  await page.goto("/register");
  await page.getByLabel("Name").fill(name);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL(/\/dashboard$/);
}

async function deleteAccount(page: Page) {
  await page.goto("/settings");
  await page.getByRole("button", { name: "Delete my account…" }).click();
  await page.getByLabel("Confirm with your password").fill(PASSWORD);
  await page.getByRole("button", { name: "Permanently delete" }).click();
  await expect(page).toHaveURL(/\/$/);
}

test("plans, email verification prompt, password reset request, CLI-made admin console", async ({ browser }) => {
  test.setTimeout(3 * 60_000);
  const stamp = Date.now();
  const userEmail = `e2e-user-${stamp}@example.com`;
  const adminEmail = `e2e-admin-${stamp}@example.com`;

  // A regular user: unverified banner, plan & usage, no admin link, admin API forbidden.
  const userPage = await (await browser.newContext()).newPage();
  await registerUser(userPage, userEmail, "Regular User");
  await expect(userPage.getByText(/Please verify your email/)).toBeVisible();
  await expect(userPage.getByRole("link", { name: "Admin" })).toHaveCount(0);
  await userPage.goto("/settings");
  await expect(userPage.getByText("Plan & usage")).toBeVisible();
  await expect(userPage.getByText("mock interviews")).toBeVisible();
  expect((await userPage.request.get("/api/v1/admin/overview")).status()).toBe(403);

  // Forgot password (signed out): same neutral answer for any address.
  const anon = await (await browser.newContext()).newPage();
  await anon.goto("/login");
  await anon.getByRole("link", { name: "Forgot password?" }).click();
  // The (hidden, preserved) login page also has an "Email" field: use the visible one.
  await expect(anon.getByText("Forgot your password?")).toBeVisible();
  await anon.getByLabel("Email").filter({ visible: true }).fill(`nobody-${stamp}@example.com`);
  await anon.getByRole("button", { name: "Send reset link" }).click();
  await expect(anon.getByText(/If an account exists for that email/)).toBeVisible();

  // The admin is created ONLY with the CLI.
  const adminPage = await (await browser.newContext()).newPage();
  await registerUser(adminPage, adminEmail, "Platform Admin");
  execFileSync("uv", ["run", "python", "-m", "app.cli", "admin", "grant", adminEmail, "--yes"], { cwd: API_DIR });
  await adminPage.goto("/login");
  await adminPage.getByLabel("Email").fill(adminEmail);
  await adminPage.getByLabel("Password").fill(PASSWORD);
  await adminPage.getByRole("button", { name: "Sign in" }).click();
  await adminPage.getByRole("link", { name: "Admin" }).first().click();
  await expect(adminPage.getByRole("heading", { name: "Admin" })).toBeVisible();
  await expect(adminPage.getByText("AI by feature")).toBeVisible();
  await expect(adminPage.getByLabel("Provider health")).toContainText("ollama up");

  // Change the user's plan and suspend them (reason required, audited).
  await adminPage.getByRole("tab", { name: "Users" }).click();
  await adminPage.getByLabel("Search users by email or name").fill(userEmail);
  await adminPage.getByRole("button", { name: `Manage ${userEmail}` }).click();
  const dialog = adminPage.getByRole("dialog");
  await expect(dialog.getByRole("button", { name: "Change plan" })).toBeDisabled();
  await dialog.getByLabel("Reason (required for any change)").fill(`E2E beta tester ${stamp}`);
  await dialog.getByLabel("Plan").selectOption("pro");
  await dialog.getByRole("button", { name: "Change plan" }).click();
  await expect(dialog.getByText(/plan Pro|plan pro/)).toBeVisible();
  await dialog.getByLabel("Reason (required for any change)").fill(`E2E suspension check ${stamp}`);
  adminPage.once("dialog", (d) => void d.accept());
  await dialog.getByRole("button", { name: "Suspend account" }).click();
  await expect(dialog.getByRole("button", { name: "Reactivate account" })).toBeVisible();
  await adminPage.keyboard.press("Escape");

  // The suspended user is signed out on their next request.
  expect((await userPage.request.get("/api/v1/auth/me")).status()).toBe(401);

  await adminPage.getByRole("tab", { name: "Audit log" }).click();
  // Audit rows outlive deleted accounts, so match this run's rows by their unique reasons.
  const row = (reason: string) => adminPage.locator("tr").filter({ hasText: `${reason} ${stamp}` });
  await expect(row("E2E suspension check")).toContainText("admin.user_suspended");
  await expect(row("E2E suspension check")).toContainText(adminEmail);
  await expect(row("E2E beta tester")).toContainText("admin.plan_changed");
  await expect(adminPage.getByText("cli.admin_granted").first()).toBeVisible();

  // Clean up: reactivate + delete the user, then the admin deletes their own account.
  await adminPage.getByRole("tab", { name: "Users" }).click();
  await adminPage.getByRole("button", { name: `Manage ${userEmail}` }).click();
  await adminPage.getByRole("dialog").getByLabel("Reason (required for any change)").fill("E2E cleanup");
  await adminPage.getByRole("dialog").getByRole("button", { name: "Reactivate account" }).click();
  await expect(adminPage.getByRole("dialog").getByRole("button", { name: "Suspend account" })).toBeVisible();
  await adminPage.keyboard.press("Escape");
  await userPage.goto("/login");
  await userPage.getByLabel("Email").fill(userEmail);
  await userPage.getByLabel("Password").fill(PASSWORD);
  await userPage.getByRole("button", { name: "Sign in" }).click();
  await expect(userPage).toHaveURL(/\/dashboard$/);
  await deleteAccount(userPage);
  await deleteAccount(adminPage);
});
