import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const WCAG_22_AA_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];
const ALLOWED_LOCAL_HOSTS = new Set(["localhost", "127.0.0.1"]);

function trackExternalRequests(page: Page): string[] {
  const externalRequests: string[] = [];
  page.on("request", (request) => {
    const rawUrl = request.url();
    if (rawUrl.startsWith("data:") || rawUrl.startsWith("blob:")) {
      return;
    }
    try {
      const parsed = new URL(rawUrl);
      if (!ALLOWED_LOCAL_HOSTS.has(parsed.hostname)) {
        externalRequests.push(rawUrl);
      }
    } catch {
      externalRequests.push(rawUrl);
    }
  });
  return externalRequests;
}

async function assertWcag22AAClean(page: Page, viewName: string): Promise<void> {
  const results = await new AxeBuilder({ page })
    .withTags(WCAG_22_AA_TAGS)
    .analyze();

  const summary = results.violations.map((violation) => ({
    id: violation.id,
    impact: violation.impact,
    help: violation.help,
    nodes: violation.nodes.map((node) => ({
      target: node.target,
      failureSummary: node.failureSummary,
    })),
  }));

  expect(
    results.violations,
    `WCAG 2.2 AA violations on ${viewName}:\n${JSON.stringify(summary, null, 2)}`,
  ).toEqual([]);
}

test.describe("onech Studio WCAG 2.2 AA & Offline E2E", () => {
  test("Draft-Only Calibration banner and workspace pass WCAG 2.2 AA (Light theme)", async ({
    page,
  }) => {
    const externalRequests = trackExternalRequests(page);

    await page.goto("/", { waitUntil: "networkidle" });
    await expect(
      page.getByRole("heading", { name: /onech Studio/i }),
    ).toBeVisible();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light");

    await expect(
      page.getByRole("status").filter({ hasText: "Draft-only calibration workspace." }),
    ).toBeVisible();

    await assertWcag22AAClean(page, "Calibration workspace (Light)");
    expect(externalRequests, "External network requests detected").toEqual([]);
  });

  test("Calibration workspace passes WCAG 2.2 AA (Dark theme)", async ({
    page,
  }) => {
    const externalRequests = trackExternalRequests(page);

    await page.goto("/", { waitUntil: "networkidle" });
    await page.getByRole("button", { name: /Switch to dark theme/i }).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");

    await assertWcag22AAClean(page, "Calibration workspace (Dark)");
    expect(externalRequests, "External network requests detected").toEqual([]);
  });

  test("Git PR bundle export modal opens, passes WCAG 2.2 AA, and closes with Escape (Light & Dark)", async ({
    page,
  }) => {
    const externalRequests = trackExternalRequests(page);

    await page.goto("/", { waitUntil: "networkidle" });

    // Light theme modal check
    await page.getByRole("button", { name: /Export draft as Git PR/i }).click();
    const dialog = page.getByRole("dialog", {
      name: /Export calibration draft as pull request bundle/i,
    });
    await expect(dialog).toBeVisible();
    await assertWcag22AAClean(page, "Git PR export modal (Light)");

    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();

    // Dark theme modal check
    await page.getByRole("button", { name: /Switch to dark theme/i }).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");

    await page.getByRole("button", { name: /Export draft as Git PR/i }).click();
    await expect(dialog).toBeVisible();
    await assertWcag22AAClean(page, "Git PR export modal (Dark)");

    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();

    expect(externalRequests, "External network requests detected").toEqual([]);
  });
});
