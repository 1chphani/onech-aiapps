import { expect, test } from "@playwright/test";

// The preview server sends the production CSP (see csp.mjs). If anything in the bundle
// needs eval or an off-origin script, the browser blocks it and the app renders blank (#35).
test("renders under the production Content-Security-Policy with no violations", async ({ page }) => {
  const violations: string[] = [];
  page.on("console", (msg) => {
    if (msg.type() === "error" && /Content Security Policy|unsafe-eval/i.test(msg.text())) {
      violations.push(msg.text());
    }
  });
  await page.addInitScript(() => {
    document.addEventListener("securitypolicyviolation", (e) => {
      (window as unknown as { __cspViolations: string[] }).__cspViolations ??= [];
      (window as unknown as { __cspViolations: string[] }).__cspViolations.push(
        `${e.violatedDirective} ${e.blockedURI}`,
      );
    });
  });

  const response = await page.goto("/");
  expect(response?.headers()["content-security-policy"]).toContain("script-src 'self'");
  await expect(page.locator("#root")).not.toBeEmpty();
  await expect(page.getByRole("heading").first()).toBeVisible();

  const fromEvents = await page.evaluate(
    () => (window as unknown as { __cspViolations?: string[] }).__cspViolations ?? [],
  );
  expect([...violations, ...fromEvents]).toEqual([]);
});
