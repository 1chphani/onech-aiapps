import { describe, expect, it } from "vitest";
import {
  validateBundle,
  validateCustomer,
  validateDeps,
  validatePolicy,
  validateRequirements,
  validateState,
} from "../lib/contracts";
import {
  BLUEPRINT_PRESETS,
  SAMPLE_DEPS_GRAPH,
  SAMPLE_STATE_ENVELOPE,
} from "../lib/presets";
import {
  addCustomMultiSelectValue,
  calculateReadiness,
  summarizeDrift,
  toggleMultiSelectValue,
} from "../lib/readiness";
import { buildExportBundle } from "../lib/yaml";

describe("Contract validation via Ajv 2020-12", () => {
  it("validates all deterministic presets against canonical v1 schemas", () => {
    expect(BLUEPRINT_PRESETS.length).toBeGreaterThanOrEqual(3);

    for (const preset of BLUEPRINT_PRESETS) {
      const result = validateBundle(preset.bundle);
      expect(result.valid, `Preset ${preset.id} failed validation`).toBe(true);
      expect(result.totalIssues).toBe(0);
    }
  });

  it("rejects invalid customer metadata fields", () => {
    const res = validateCustomer({
      customer_id: "INVALID_ID",
      name: "",
      aws_account_id: "12345",
      region: "singapore",
    });
    expect(res.valid).toBe(false);
    expect(res.issues.length).toBeGreaterThanOrEqual(4);
  });

  it("rejects invalid requirements language tags and unknown properties", () => {
    const res = validateRequirements({
      apps: [{ recipe: "doc-ai-erp" }],
      languages: ["english"],
      unexpected_field: true,
    });
    expect(res.valid).toBe(false);
    expect(res.issues.some((i) => i.keyword === "pattern")).toBe(true);
    expect(res.issues.some((i) => i.keyword === "additionalProperties")).toBe(true);
  });

  it("rejects unsupported data_residency and geo_allowed values in policy", () => {
    const res = validatePolicy({
      data_residency: "eu_only",
      geo_allowed: ["extract"],
    });
    expect(res.valid).toBe(false);
    expect(res.issues.length).toBeGreaterThanOrEqual(2);
  });

  it("validates sample deps.json and state.json fixtures", () => {
    expect(validateDeps(SAMPLE_DEPS_GRAPH).valid).toBe(true);
    expect(validateState(SAMPLE_STATE_ENVELOPE).valid).toBe(true);
  });

  it("rejects malformed deps.json and state.json payloads", () => {
    expect(validateDeps({ schema: "onech.deps/999", nodes: [], edges: [], leaves: [] }).valid).toBe(
      false,
    );
    expect(
      validateState({
        ...SAMPLE_STATE_ENVELOPE,
        schema: "onech.state/2",
      }).valid,
    ).toBe(false);
  });
});

describe("Canonical YAML and bundle export", () => {
  it("produces deterministic YAML and JSON output for presets", () => {
    const preset = BLUEPRINT_PRESETS[0];
    const files = buildExportBundle(preset.bundle);

    expect(files.requirementsYaml).toContain("recipe: doc-ai-erp");
    expect(files.requirementsYaml).toContain("tenancy_mode: pooled");
    expect(files.policyYaml).toContain("data_residency: region_only");
    expect(files.policyYaml).toContain("sector: bfsi");
    expect(JSON.parse(files.customerJson)).toEqual(preset.bundle.customer);
  });
});

describe("Extensible multi-select helpers", () => {
  const langPattern = /^[a-z]{2}(-[A-Z]{2})?$/;

  it("adds valid custom language codes and rejects duplicates or invalid formats", () => {
    const added = addCustomMultiSelectValue(["en", "th"], "ja", langPattern);
    expect(added.added).toBe(true);
    expect(added.nextValues).toEqual(["en", "th", "ja"]);

    const duplicate = addCustomMultiSelectValue(["en", "th"], "th", langPattern);
    expect(duplicate.added).toBe(false);
    expect(duplicate.error).toContain("already selected");

    const invalid = addCustomMultiSelectValue(["en"], "Japanese", langPattern);
    expect(invalid.added).toBe(false);
    expect(invalid.error).toBeTruthy();
  });

  it("toggles existing and new values cleanly", () => {
    expect(toggleMultiSelectValue(["en", "th"], "th")).toEqual(["en"]);
    expect(toggleMultiSelectValue(["en"], "vi")).toEqual(["en", "vi"]);
  });
});

describe("Readiness and 5-dimension drift calculation", () => {
  it("computes readiness percentage and blocking counts by owner and phase", () => {
    const summary = calculateReadiness(SAMPLE_DEPS_GRAPH);
    expect(summary.totalLeaves).toBe(6);
    expect(summary.resolvedLeaves).toBe(3);
    expect(summary.readinessPercent).toBe(50);
    expect(summary.blockingTotal).toBe(3);
    expect(summary.blockingByOwner).toEqual({
      customer: 2,
      "1cloudhub": 1,
    });
    expect(summary.blockingByPhase).toEqual({
      pre_generate: 1,
      pre_deploy: 2,
    });
  });

  it("summarizes all 5 drift dimensions accurately", () => {
    const drift = summarizeDrift(SAMPLE_STATE_ENVELOPE);
    expect(drift.total).toBe(5);
    expect(drift.byDimension).toEqual({
      infra: 1,
      requirement: 1,
      schema: 1,
      quality: 1,
      cost: 1,
    });
    expect(drift.bySeverity).toEqual({
      blocking: 1,
      warning: 2,
      info: 2,
    });
  });
});
