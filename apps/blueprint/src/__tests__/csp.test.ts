import { describe, expect, it } from "vitest";
import { PRODUCTION_CSP } from "../../csp.mjs";
import appStackSrc from "../../../../infra/stacks/app_stack.py?raw";
import generatedValidators from "../lib/generated/contract-validators.js?raw";

function cloudFrontCsp(): string {
  const block = /content_security_policy=\(\s*([\s\S]*?)\s*\),/.exec(appStackSrc);
  if (!block) throw new Error("CSP literal not found in infra/stacks/app_stack.py");
  return [...block[1].matchAll(/"([^"]*)"/g)].map((m) => m[1]).join("").trim().replace(/;\s*$/, "");
}

describe("Production CSP (#35)", () => {
  it("vite preview serves exactly the CSP CloudFront sends", () => {
    expect(PRODUCTION_CSP).toBe(cloudFrontCsp());
  });

  it("does not allow eval", () => {
    expect(PRODUCTION_CSP).not.toContain("unsafe-eval");
  });

  it("generated validators need no eval at runtime", () => {
    expect(generatedValidators).not.toMatch(/new Function|\beval\(/);
  });
});
