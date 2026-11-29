import type {
  DependencyOwner,
  DependencyPhase,
  DepsGraph,
  DriftKind,
  DriftSeverity,
  LeafStatus,
  StateEnvelope,
} from "./contracts";

export interface ReadinessSummary {
  totalLeaves: number;
  resolvedLeaves: number;
  readinessPercent: number;
  blockingTotal: number;
  blockingByOwner: Record<DependencyOwner, number>;
  blockingByPhase: Record<DependencyPhase, number>;
  statusCounts: Record<LeafStatus, number>;
}

export interface DriftSummary {
  total: number;
  byDimension: Record<DriftKind, number>;
  bySeverity: Record<DriftSeverity, number>;
}

export const DRIFT_DIMENSIONS: readonly DriftKind[] = [
  "infra",
  "requirement",
  "schema",
  "quality",
  "cost",
];

export function calculateReadiness(deps: DepsGraph): ReadinessSummary {
  const statusCounts: Record<LeafStatus, number> = {
    unknown: 0,
    provided: 0,
    verified: 0,
    waived: 0,
  };

  const blockingByOwner: Record<DependencyOwner, number> = {
    customer: 0,
    "1cloudhub": 0,
  };

  const blockingByPhase: Record<DependencyPhase, number> = {
    pre_generate: 0,
    pre_deploy: 0,
  };

  let blockingTotal = 0;

  for (const leaf of deps.leaves) {
    statusCounts[leaf.status] += 1;

    if (leaf.blocking && leaf.status === "unknown") {
      blockingTotal += 1;
      blockingByOwner[leaf.owner] += 1;
      blockingByPhase[leaf.phase] += 1;
    }
  }

  const totalLeaves = deps.leaves.length;
  const resolvedLeaves =
    statusCounts.provided + statusCounts.verified + statusCounts.waived;
  const readinessPercent =
    totalLeaves === 0 ? 100 : Math.round((resolvedLeaves / totalLeaves) * 100);

  return {
    totalLeaves,
    resolvedLeaves,
    readinessPercent,
    blockingTotal,
    blockingByOwner,
    blockingByPhase,
    statusCounts,
  };
}

export function summarizeDrift(state: StateEnvelope): DriftSummary {
  const byDimension: Record<DriftKind, number> = {
    infra: 0,
    requirement: 0,
    schema: 0,
    quality: 0,
    cost: 0,
  };

  const bySeverity: Record<DriftSeverity, number> = {
    blocking: 0,
    warning: 0,
    info: 0,
  };

  for (const item of state.drift) {
    byDimension[item.kind] += 1;
    bySeverity[item.severity] += 1;
  }

  return {
    total: state.drift.length,
    byDimension,
    bySeverity,
  };
}

export interface AddOptionResult {
  added: boolean;
  nextValues: string[];
  error: string | null;
}

export function addCustomMultiSelectValue(
  currentValues: string[],
  rawInput: string,
  pattern?: RegExp,
  patternHint?: string,
): AddOptionResult {
  const trimmed = rawInput.trim();
  if (!trimmed) {
    return {
      added: false,
      nextValues: currentValues,
      error: "Enter a value before adding.",
    };
  }
  if (pattern && !pattern.test(trimmed)) {
    return {
      added: false,
      nextValues: currentValues,
      error: patternHint ?? "Value does not match the required format.",
    };
  }
  if (currentValues.includes(trimmed)) {
    return {
      added: false,
      nextValues: currentValues,
      error: `"${trimmed}" is already selected.`,
    };
  }
  return {
    added: true,
    nextValues: [...currentValues, trimmed],
    error: null,
  };
}

export function toggleMultiSelectValue(
  currentValues: string[],
  value: string,
): string[] {
  if (currentValues.includes(value)) {
    return currentValues.filter((item) => item !== value);
  }
  return [...currentValues, value];
}
