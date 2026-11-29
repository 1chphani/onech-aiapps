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

test.describe("onech Desk WCAG 2.2 AA & Offline E2E", () => {
  test("Source-Proof Grounding split view, low-confidence highlighting, and self-approval block (Light theme)", async ({
    page,
  }) => {
    const externalRequests = trackExternalRequests(page);

    await page.goto("/", { waitUntil: "networkidle" });
    await expect(
      page.getByRole("heading", { name: "onech Desk" }),
    ).toBeVisible();
    await expect(page.locator("html[data-theme='light']")).toBeVisible();

    // Source-Proof Grounding split view is rendered with low-confidence amber highlighting enabled by default
    await expect(
      page.getByRole("region", { name: /Review workspace for INV-SG-2026-0418/i }),
    ).toBeVisible();
    await expect(
      page.getByText("Paired source proof", { exact: true }),
    ).toBeVisible();

    const highlightToggle = page.getByRole("button", {
      name: /Highlight low-confidence/i,
    });
    await expect(highlightToggle).toHaveAttribute("aria-pressed", "true");
    await expect(
      page.locator("[data-low-confidence='true'][data-highlighted='true']").first(),
    ).toBeVisible();

    await assertWcag22AAClean(page, "Review queue (Light)");

    // Trigger proposer != approver self-approval block by switching reviewer to proposer (ops.wei.lin)
    await page.locator("#desk-reviewer-switcher").selectOption("ops.wei.lin");
    const selfApprovalAlert = page.getByRole("alert");
    await expect(selfApprovalAlert).toContainText(
      "Approval blocked: proposer cannot approve own item",
    );
    await expect(
      page.getByRole("button", { name: "Approve item" }),
    ).toBeDisabled();

    await assertWcag22AAClean(page, "Review queue with self-approval block (Light)");
    expect(externalRequests, "External network requests detected").toEqual([]);
  });

  test("Review queue, Cost & usage, and Audit log tabs pass WCAG 2.2 AA in Dark theme", async ({
    page,
  }) => {
    const externalRequests = trackExternalRequests(page);

    await page.goto("/", { waitUntil: "networkidle" });
    await page.getByRole("button", { name: /Switch to dark mode/i }).click();
    await expect(page.locator("html[data-theme='dark']")).toBeVisible();

    await assertWcag22AAClean(page, "Review queue (Dark)");

    // Trigger self-approval block in dark mode as well
    await page.locator("#desk-reviewer-switcher").selectOption("ops.wei.lin");
    await expect(page.getByRole("alert")).toContainText(
      "Approval blocked: proposer cannot approve own item",
    );
    await assertWcag22AAClean(page, "Review queue with self-approval block (Dark)");

    await page.getByRole("tab", { name: /Cost & usage/i }).click();
    await assertWcag22AAClean(page, "Cost & usage (Dark)");

    await page.getByRole("tab", { name: /Audit log/i }).click();
    await assertWcag22AAClean(page, "Audit log (Dark)");

    expect(externalRequests, "External network requests detected").toEqual([]);
  });

  test("Cost & usage and Audit log tabs pass WCAG 2.2 AA in Light theme", async ({
    page,
  }) => {
    const externalRequests = trackExternalRequests(page);

    await page.goto("/", { waitUntil: "networkidle" });

    await page.getByRole("tab", { name: /Cost & usage/i }).click();
    await assertWcag22AAClean(page, "Cost & usage (Light)");

    await page.getByRole("tab", { name: /Audit log/i }).click();
    await assertWcag22AAClean(page, "Audit log (Light)");

    expect(externalRequests, "External network requests detected").toEqual([]);
  });
});
