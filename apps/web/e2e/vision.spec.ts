import path from "node:path";

import { expect, test } from "@playwright/test";

/**
 * Real vision + diagrams: an architecture image attached in the mentor chat is answered by the
 * LOCAL vision model (qwen2.5vl), and a Mermaid diagram written by the mentor renders as SVG.
 */
const PASSWORD = "e2e-password-123";

test("mentor reads an attached diagram locally and draws Mermaid diagrams", async ({ page }) => {
  test.setTimeout(12 * 60_000);
  await page.goto("/register");
  await page.getByLabel("Name").fill("Vision Tester");
  await page.getByLabel("Email").fill(`e2e-vision-${Date.now()}@example.com`);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL(/\/dashboard$/);

  await page.goto("/settings");
  await expect(page.getByText("Images & diagrams")).toBeVisible();
  await expect(page.getByText(/Illustration generator:\s*off/)).toBeVisible();

  await page.goto("/mentor");
  await page.getByRole("button", { name: "New chat" }).first().click();
  await page.getByTestId("mentor-image-input").setInputFiles(path.join(__dirname, "fixtures", "architecture.png"));
  await expect(page.getByAltText("Image to send")).toBeVisible();
  const box = page.getByLabel("Message the mentor");
  await box.fill("List the components in this diagram, in order.");
  await box.press("Enter");
  await expect(page.getByText(/local · qwen2\.5vl:7b/)).toBeVisible({ timeout: 6 * 60_000 });
  const reply = page.locator("li").filter({ hasText: /local · qwen2\.5vl/ });
  await expect(reply).toContainText(/load balancer/i);
  await expect(reply).toContainText(/postgres/i);
  await expect(page.getByAltText("Image you attached")).toBeVisible(); // served back, owner-only

  // Text follow-up goes back to the normal mentor model and can draw a Mermaid diagram.
  await box.fill("Draw that request flow as a mermaid flowchart. Reply with only the ```mermaid code block.");
  await box.press("Enter");
  await expect(page.getByText(/local · qwen3:8b/)).toBeVisible({ timeout: 5 * 60_000 });
  const diagram = page.getByRole("img", { name: "Diagram" });
  await expect(diagram.locator("svg")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText("Diagram source")).toBeVisible();

  await page.goto("/settings");
  await page.getByRole("button", { name: "Delete my account…" }).click();
  await page.getByLabel("Confirm with your password").fill(PASSWORD);
  await page.getByRole("button", { name: "Permanently delete" }).click();
  await expect(page).toHaveURL(/\/$/);
});
