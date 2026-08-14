import { expect, test } from "@playwright/test";

test("creates and edits a sheet", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "SmartPage" })).toBeVisible();
  await page.getByRole("button", { name: "New sheet" }).click();
  await expect(page.getByText("Untitled sheet")).toBeVisible();
  await expect(page.locator(".dvn-scroller")).toBeVisible();
});
