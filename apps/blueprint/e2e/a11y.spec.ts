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

test.describe("onech Blueprint WCAG 2.2 AA & 100% Offline E2E", () => {
  test("Requirements Intake tab (Light theme) has 0 WCAG 2.2 AA violations and 0 external requests", async ({
    page,
  }) => {
    const externalRequests = trackExternalRequests(page);

    await page.goto("/", { waitUntil: "networkidle" });
    await expect(
      page.getByRole("heading", { name: "onech Blueprint" }),
    ).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Requirements and policy intake" }),
    ).toHaveAttribute("aria-current", "page");
    await expect(page.locator("html")).not.toHaveAttribute(
      "data-theme",
      "dark",
    );

    await assertWcag22AAClean(page, "Requirements Intake (Light)");
    expect(externalRequests, "External network requests detected").toEqual([]);
  });

  test("Requirements Intake tab (Dark theme) has 0 WCAG 2.2 AA violations and 0 external requests", async ({
    page,
  }) => {
    const externalRequests = trackExternalRequests(page);

    await page.goto("/", { waitUntil: "networkidle" });
    await page.getByRole("button", { name: /Switch to dark mode/i }).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");

    await assertWcag22AAClean(page, "Requirements Intake (Dark)");
    expect(externalRequests, "External network requests detected").toEqual([]);
  });

  test("Readiness Viewer tab (Light theme) has 0 WCAG 2.2 AA violations and 0 external requests", async ({
    page,
  }) => {
    const externalRequests = trackExternalRequests(page);

    await page.goto("/", { waitUntil: "networkidle" });
    await page
      .getByRole("button", { name: "Readiness and drift viewer" })
      .click();
    await expect(
      page.getByRole("button", { name: "Readiness and drift viewer" }),
    ).toHaveAttribute("aria-current", "page");
    await expect(page.locator("html")).not.toHaveAttribute(
      "data-theme",
      "dark",
    );

    await assertWcag22AAClean(page, "Readiness Viewer (Light)");
    expect(externalRequests, "External network requests detected").toEqual([]);
  });

  test("Readiness Viewer tab (Dark theme) has 0 WCAG 2.2 AA violations and 0 external requests", async ({
    page,
  }) => {
    const externalRequests = trackExternalRequests(page);

    await page.goto("/", { waitUntil: "networkidle" });
    await page.getByRole("button", { name: /Switch to dark mode/i }).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");

    await page
      .getByRole("button", { name: "Readiness and drift viewer" })
      .click();
    await expect(
      page.getByRole("button", { name: "Readiness and drift viewer" }),
    ).toHaveAttribute("aria-current", "page");

    await assertWcag22AAClean(page, "Readiness Viewer (Dark)");
    expect(externalRequests, "External network requests detected").toEqual([]);
  });

  test("Mobile viewport (375x812) passes WCAG 2.2 AA on both tabs in light and dark themes", async ({
    page,
  }) => {
    const externalRequests = trackExternalRequests(page);
    await page.setViewportSize({ width: 375, height: 812 });

    await page.goto("/", { waitUntil: "networkidle" });
    await assertWcag22AAClean(page, "Requirements Intake (Mobile Light)");

    await page.getByRole("button", { name: /Switch to dark mode/i }).click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    await assertWcag22AAClean(page, "Requirements Intake (Mobile Dark)");

    await page
      .getByRole("button", { name: "Readiness and drift viewer" })
      .click();
    await assertWcag22AAClean(page, "Readiness Viewer (Mobile Dark)");

    await page.getByRole("button", { name: /Switch to light mode/i }).click();
    await expect(page.locator("html")).not.toHaveAttribute("data-theme", "dark");
    await assertWcag22AAClean(page, "Readiness Viewer (Mobile Light)");

    expect(externalRequests, "External network requests detected").toEqual([]);
  });
});
