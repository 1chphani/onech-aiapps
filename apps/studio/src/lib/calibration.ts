export type StudioAction =
  | "edit_draft"
  | "run_local_eval"
  | "export_git_pr"
  | "publish_prod";

export const DRAFT_ONLY_POLICY = Object.freeze({
  mode: "draft_only" as const,
  allowDirectProdPublish: false as const,
  requiredGateCommand: "onech aiapps gate --mode pr",
  allowedActions: [
    "edit_draft",
    "run_local_eval",
    "export_git_pr",
  ] as readonly Exclude<StudioAction, "publish_prod">[],
});

export function assertDraftOnlyAction(action: StudioAction): void {
  if (action === "publish_prod") {
    throw new Error(
      "Direct production publish is disabled in onech Studio. Export a Git PR gated by `onech aiapps gate --mode pr`.",
    );
  }
}

export interface MatchRuleConfig {
  id: string;
  label: string;
  enabled: boolean;
  toleranceAmount: number;
}

export interface CalibrationConfig {
  promptMarkdown: string;
  autoPostThreshold: number;
  bedrockModelId: string;
  region: "ap-southeast-1";
  guardrails: string[];
  matchRules: MatchRuleConfig[];
}

export interface GoldenEvalCase {
  id: string;
  scenario: string;
  currency: string;
  confidence: number;
  lineSumDelta: number;
  taxIdMatched: boolean;
  expectedDecision: "auto_posted" | "routed_to_hitl";
}

export type EvalDecision = "auto_posted" | "routed_to_hitl";

export interface CaseEvalComparison {
  caseId: string;
  scenario: string;
  confidence: number;
  expectedDecision: EvalDecision;
  prodDecision: EvalDecision;
  draftDecision: EvalDecision;
  prodCorrect: boolean;
  draftCorrect: boolean;
  change: "unchanged" | "improved" | "regressed";
}

export interface CalibrationEvalSummary {
  totalCases: number;
  prodAccuracy: number;
  draftAccuracy: number;
  accuracyDelta: number;
  prodAutoPostRate: number;
  draftAutoPostRate: number;
  prodHitlCount: number;
  draftHitlCount: number;
  improvements: number;
  regressions: number;
  cases: CaseEvalComparison[];
}

export interface CalibrationPrBundle {
  schemaVersion: "onech.studio.pr-bundle/1";
  draftOnly: true;
  allowDirectProdPublish: false;
  branchName: string;
  commitMessage: string;
  gateCommand: string;
  contentDigest: string;
  unifiedDiff: string;
  files: {
    "prompt.md": string;
    "calibration.yaml": string;
  };
  evalSummary: {
    draftAccuracy: number;
    accuracyDelta: number;
    regressions: number;
    improvements: number;
  };
}

export const APPROVED_SINGAPORE_MODELS = [
  {
    id: "anthropic.claude-sonnet-5",
    label: "Claude Sonnet 5 (ap-southeast-1 in-region)",
  },
  {
    id: "apac.amazon.nova-pro-v1:0",
    label: "Amazon Nova Pro v1 (APAC geo · requires geo_allowed)",
  },
] as const;

export const DEFAULT_GUARDRAIL_PRESETS = [
  "Redact NRIC and bank account numbers",
  "Require HITL on currency mismatch",
  "Block ungrounded SAP posting fields",
  "Enforce region_only Bedrock routing",
] as const;

export const PROD_BASELINE_CONFIG: CalibrationConfig = {
  promptMarkdown: [
    "# AP Invoice Extraction Policy",
    "Extract vendor_id, invoice_number, currency, line_items, and grand_total.",
    "Cite bounding-box coordinates for every monetary field.",
    "Route to Finance Operations Desk when line sum delta exceeds tolerance.",
  ].join("\n"),
  autoPostThreshold: 0.95,
  bedrockModelId: "anthropic.claude-sonnet-5",
  region: "ap-southeast-1",
  guardrails: [
    "Redact NRIC and bank account numbers",
    "Require HITL on currency mismatch",
    "Enforce region_only Bedrock routing",
  ],
  matchRules: [
    {
      id: "total_equals_sum_of_lines",
      label: "Total equals sum of line items",
      enabled: true,
      toleranceAmount: 0.05,
    },
    {
      id: "vendor_tax_id_match",
      label: "Vendor tax ID matches master record",
      enabled: true,
      toleranceAmount: 0,
    },
  ],
};

export const GOLDEN_EVAL_CASES: GoldenEvalCase[] = [
  {
    id: "EV-101",
    scenario: "Standard SGD recurring SaaS invoice",
    currency: "SGD",
    confidence: 0.97,
    lineSumDelta: 0.0,
    taxIdMatched: true,
    expectedDecision: "auto_posted",
  },
  {
    id: "EV-102",
    scenario: "Thai vendor invoice with rounding diff 0.04",
    currency: "THB",
    confidence: 0.92,
    lineSumDelta: 0.04,
    taxIdMatched: true,
    expectedDecision: "auto_posted",
  },
  {
    id: "EV-103",
    scenario: "Logistics invoice with line sum discrepancy 40.00",
    currency: "SGD",
    confidence: 0.96,
    lineSumDelta: 40.0,
    taxIdMatched: true,
    expectedDecision: "routed_to_hitl",
  },
  {
    id: "EV-104",
    scenario: "New supplier with unmatched GST registration",
    currency: "SGD",
    confidence: 0.98,
    lineSumDelta: 0.0,
    taxIdMatched: false,
    expectedDecision: "routed_to_hitl",
  },
  {
    id: "EV-105",
    scenario: "Vietnamese freight invoice with faded scan",
    currency: "VND",
    confidence: 0.81,
    lineSumDelta: 0.0,
    taxIdMatched: true,
    expectedDecision: "routed_to_hitl",
  },
  {
    id: "EV-106",
    scenario: "Malaysian hardware PO three-way match",
    currency: "MYR",
    confidence: 0.91,
    lineSumDelta: 0.02,
    taxIdMatched: true,
    expectedDecision: "auto_posted",
  },
];

export function decideCaseOutcome(
  config: CalibrationConfig,
  evalCase: GoldenEvalCase,
): EvalDecision {
  if (evalCase.confidence < config.autoPostThreshold) {
    return "routed_to_hitl";
  }

  const lineSumRule = config.matchRules.find(
    (rule) => rule.id === "total_equals_sum_of_lines",
  );
  if (
    lineSumRule?.enabled &&
    evalCase.lineSumDelta > lineSumRule.toleranceAmount
  ) {
    return "routed_to_hitl";
  }

  const taxIdRule = config.matchRules.find(
    (rule) => rule.id === "vendor_tax_id_match",
  );
  if (taxIdRule?.enabled && !evalCase.taxIdMatched) {
    return "routed_to_hitl";
  }

  return "auto_posted";
}

function roundRate(value: number): number {
  return Math.round(value * 10000) / 10000;
}

export function evaluateCalibrationDraft(
  prodConfig: CalibrationConfig,
  draftConfig: CalibrationConfig,
  goldenCases: GoldenEvalCase[] = GOLDEN_EVAL_CASES,
): CalibrationEvalSummary {
  const totalCases = goldenCases.length;
  let prodCorrectCount = 0;
  let draftCorrectCount = 0;
  let prodAutoPostCount = 0;
  let draftAutoPostCount = 0;
  let improvements = 0;
  let regressions = 0;

  const cases: CaseEvalComparison[] = goldenCases.map((evalCase) => {
    const prodDecision = decideCaseOutcome(prodConfig, evalCase);
    const draftDecision = decideCaseOutcome(draftConfig, evalCase);
    const prodCorrect = prodDecision === evalCase.expectedDecision;
    const draftCorrect = draftDecision === evalCase.expectedDecision;

    if (prodCorrect) prodCorrectCount += 1;
    if (draftCorrect) draftCorrectCount += 1;
    if (prodDecision === "auto_posted") prodAutoPostCount += 1;
    if (draftDecision === "auto_posted") draftAutoPostCount += 1;

    let change: CaseEvalComparison["change"] = "unchanged";
    if (!prodCorrect && draftCorrect) {
      change = "improved";
      improvements += 1;
    } else if (prodCorrect && !draftCorrect) {
      change = "regressed";
      regressions += 1;
    }

    return {
      caseId: evalCase.id,
      scenario: evalCase.scenario,
      confidence: evalCase.confidence,
      expectedDecision: evalCase.expectedDecision,
      prodDecision,
      draftDecision,
      prodCorrect,
      draftCorrect,
      change,
    };
  });

  const prodAccuracy =
    totalCases === 0 ? 0 : roundRate(prodCorrectCount / totalCases);
  const draftAccuracy =
    totalCases === 0 ? 0 : roundRate(draftCorrectCount / totalCases);

  return {
    totalCases,
    prodAccuracy,
    draftAccuracy,
    accuracyDelta: roundRate(draftAccuracy - prodAccuracy),
    prodAutoPostRate:
      totalCases === 0 ? 0 : roundRate(prodAutoPostCount / totalCases),
    draftAutoPostRate:
      totalCases === 0 ? 0 : roundRate(draftAutoPostCount / totalCases),
    prodHitlCount: totalCases - prodAutoPostCount,
    draftHitlCount: totalCases - draftAutoPostCount,
    improvements,
    regressions,
    cases,
  };
}

export function serializeCalibrationYaml(config: CalibrationConfig): string {
  const guardrailLines = config.guardrails
    .map((item) => `  - "${item.replace(/"/g, '\\"')}"`)
    .join("\n");
  const ruleLines = config.matchRules
    .map(
      (rule) =>
        `  - id: ${rule.id}\n    enabled: ${rule.enabled}\n    tolerance_amount: ${rule.toleranceAmount.toFixed(2)}`,
    )
    .join("\n");

  return [
    `# Draft-only calibration config — gated by: ${DRAFT_ONLY_POLICY.requiredGateCommand}`,
    `region: ${config.region}`,
    `bedrock_model_id: ${config.bedrockModelId}`,
    `auto_post_threshold: ${config.autoPostThreshold.toFixed(2)}`,
    "guardrails:",
    guardrailLines || "  []",
    "match_rules:",
    ruleLines || "  []",
    "",
  ].join("\n");
}

function buildFileUnifiedDiff(
  filename: string,
  beforeText: string,
  afterText: string,
): string {
  if (beforeText === afterText) {
    return "";
  }
  const beforeLines = beforeText.split("\n");
  const afterLines = afterText.split("\n");
  const diffLines = [
    `--- a/${filename}`,
    `+++ b/${filename}`,
    `@@ -1,${beforeLines.length} +1,${afterLines.length} @@`,
    ...beforeLines.map((line) => `-${line}`),
    ...afterLines.map((line) => `+${line}`),
  ];
  return diffLines.join("\n");
}

function deterministicHexHash(input: string): string {
  let h1 = 0x811c9dc5;
  let h2 = 0x01000193;
  for (let i = 0; i < input.length; i += 1) {
    const ch = input.charCodeAt(i);
    h1 = Math.imul(h1 ^ ch, 0x01000193) >>> 0;
    h2 = Math.imul(h2 ^ (ch + i), 0x85ebca6b) >>> 0;
  }
  return (
    h1.toString(16).padStart(8, "0") + h2.toString(16).padStart(8, "0")
  );
}

export function buildCalibrationPrBundle(
  prodConfig: CalibrationConfig,
  draftConfig: CalibrationConfig,
  evalSummary: CalibrationEvalSummary,
): CalibrationPrBundle {
  assertDraftOnlyAction("export_git_pr");

  const prodYaml = serializeCalibrationYaml(prodConfig);
  const draftYaml = serializeCalibrationYaml(draftConfig);
  const promptDiff = buildFileUnifiedDiff(
    "prompt.md",
    prodConfig.promptMarkdown,
    draftConfig.promptMarkdown,
  );
  const yamlDiff = buildFileUnifiedDiff("calibration.yaml", prodYaml, draftYaml);
  const unifiedDiff = [promptDiff, yamlDiff].filter(Boolean).join("\n\n");
  const digest = deterministicHexHash(
    `${draftConfig.promptMarkdown}\n---\n${draftYaml}`,
  );

  return {
    schemaVersion: "onech.studio.pr-bundle/1",
    draftOnly: true,
    allowDirectProdPublish: false,
    branchName: `calibration/draft-${digest.slice(0, 8)}`,
    commitMessage: `chore(calibration): update threshold to ${draftConfig.autoPostThreshold.toFixed(2)} and rules [draft PR]`,
    gateCommand: DRAFT_ONLY_POLICY.requiredGateCommand,
    contentDigest: digest,
    unifiedDiff:
      unifiedDiff || "# No changes relative to production baseline.",
    files: {
      "prompt.md": draftConfig.promptMarkdown,
      "calibration.yaml": draftYaml,
    },
    evalSummary: {
      draftAccuracy: evalSummary.draftAccuracy,
      accuracyDelta: evalSummary.accuracyDelta,
      regressions: evalSummary.regressions,
      improvements: evalSummary.improvements,
    },
  };
}
