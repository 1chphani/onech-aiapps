import { describe, expect, it } from "vitest";
import {
  DRAFT_ONLY_POLICY,
  GOLDEN_EVAL_CASES,
  PROD_BASELINE_CONFIG,
  assertDraftOnlyAction,
  buildCalibrationPrBundle,
  evaluateCalibrationDraft,
  type CalibrationConfig,
} from "../lib/calibration";

describe("onech Studio (Draft-Only Calibration Playground)", () => {
  it("enforces draft-only guard and blocks direct production publish", () => {
    expect(DRAFT_ONLY_POLICY.mode).toBe("draft_only");
    expect(DRAFT_ONLY_POLICY.allowDirectProdPublish).toBe(false);
    expect(DRAFT_ONLY_POLICY.requiredGateCommand).toBe(
      "onech aiapps gate --mode pr",
    );
    expect(() => assertDraftOnlyAction("edit_draft")).not.toThrow();
    expect(() => assertDraftOnlyAction("export_git_pr")).not.toThrow();
    expect(() => assertDraftOnlyAction("publish_prod")).toThrow(
      /Direct production publish is disabled/,
    );
  });

  it("calculates threshold and match-rule calibration accuracy and detects regressions", () => {
    // Baseline threshold 0.95 routes EV-102 (0.92) and EV-106 (0.91) to HITL
    const baselineEval = evaluateCalibrationDraft(
      PROD_BASELINE_CONFIG,
      PROD_BASELINE_CONFIG,
      GOLDEN_EVAL_CASES,
    );
    expect(baselineEval.totalCases).toBe(6);
    expect(baselineEval.regressions).toBe(0);
    expect(baselineEval.prodAccuracy).toBeCloseTo(4 / 6, 4);

    // Lowering threshold to 0.90 improves EV-102 and EV-106 with 0 regressions
    const improvedDraft: CalibrationConfig = {
      ...PROD_BASELINE_CONFIG,
      autoPostThreshold: 0.9,
    };
    const improvedEval = evaluateCalibrationDraft(
      PROD_BASELINE_CONFIG,
      improvedDraft,
      GOLDEN_EVAL_CASES,
    );
    expect(improvedEval.improvements).toBe(2);
    expect(improvedEval.regressions).toBe(0);
    expect(improvedEval.draftAccuracy).toBe(1);
    expect(improvedEval.accuracyDelta).toBeGreaterThan(0);

    // Lowering threshold to 0.75 AND disabling tax ID check introduces regressions
    const regressedDraft: CalibrationConfig = {
      ...PROD_BASELINE_CONFIG,
      autoPostThreshold: 0.75,
      matchRules: PROD_BASELINE_CONFIG.matchRules.map((rule) =>
        rule.id === "vendor_tax_id_match" ? { ...rule, enabled: false } : rule,
      ),
    };
    const regressedEval = evaluateCalibrationDraft(
      PROD_BASELINE_CONFIG,
      regressedDraft,
      GOLDEN_EVAL_CASES,
    );
    expect(regressedEval.regressions).toBe(2);
  });

  it("generates a deterministic Git PR diff and bundle gated by onech aiapps gate", () => {
    const draft: CalibrationConfig = {
      ...PROD_BASELINE_CONFIG,
      autoPostThreshold: 0.9,
      promptMarkdown: `${PROD_BASELINE_CONFIG.promptMarkdown}\nAlways verify vendor tax registration.`,
    };
    const summary = evaluateCalibrationDraft(
      PROD_BASELINE_CONFIG,
      draft,
      GOLDEN_EVAL_CASES,
    );

    const bundleA = buildCalibrationPrBundle(
      PROD_BASELINE_CONFIG,
      draft,
      summary,
    );
    const bundleB = buildCalibrationPrBundle(
      PROD_BASELINE_CONFIG,
      draft,
      summary,
    );

    expect(bundleA).toEqual(bundleB);
    expect(bundleA.draftOnly).toBe(true);
    expect(bundleA.allowDirectProdPublish).toBe(false);
    expect(bundleA.gateCommand).toBe("onech aiapps gate --mode pr");
    expect(bundleA.branchName).toMatch(/^calibration\/draft-[0-9a-f]{8}$/);
    expect(bundleA.unifiedDiff).toContain("--- a/prompt.md");
    expect(bundleA.unifiedDiff).toContain("+++ b/prompt.md");
    expect(bundleA.unifiedDiff).toContain("--- a/calibration.yaml");
    expect(bundleA.unifiedDiff).toContain("auto_post_threshold: 0.90");
    expect(bundleA.evalSummary.improvements).toBe(2);
    expect(bundleA.evalSummary.regressions).toBe(0);
  });
});
