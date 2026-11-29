import { assertValidTenantId } from "./db.js";
import {
  ConfigError,
  LoopDetectedError,
  MaxHopsExceededError,
  QuotaExceededError,
} from "./errors.js";

export interface StepEnvelope<T> {
  runId: string;
  tenantId: string;
  hopCount: number;
  costUsd: number;
  payload: T;
  trace: string[];
}

export interface StepResult<T> {
  payload: T;
  costUsd?: number;
}

export interface StepDefinition<T> {
  id: string;
  dependsOn?: readonly string[];
  handler: (envelope: StepEnvelope<T>) => Promise<StepResult<T>> | StepResult<T>;
}

export interface WorkflowLimits {
  maxHops?: number;
  maxCostUsd?: number;
}

/**
 * Bounded DAG workflow runner with static cycle detection (exit 10),
 * hop-count limits, and USD cost circuit breaker.
 */
export class Workflow<T> {
  private readonly steps = new Map<string, StepDefinition<T>>();
  private readonly maxHops: number;
  private readonly maxCostUsd: number;

  constructor(steps: readonly StepDefinition<T>[], limits: WorkflowLimits = {}) {
    this.maxHops = limits.maxHops ?? 10;
    this.maxCostUsd = limits.maxCostUsd ?? 5.0;

    if (this.maxHops < 1) {
      throw new ConfigError("Workflow maxHops must be >= 1.");
    }
    if (this.maxCostUsd < 0) {
      throw new ConfigError("Workflow maxCostUsd must be >= 0.");
    }

    for (const step of steps) {
      if (!step.id.trim()) {
        throw new ConfigError("Workflow step id must be non-empty.");
      }
      if (this.steps.has(step.id)) {
        throw new ConfigError(`Duplicate workflow step id '${step.id}'.`);
      }
      this.steps.set(step.id, step);
    }

    // Validate DAG references & acyclicity eagerly
    this.topologicalOrder();
  }

  /**
   * Computes a deterministic topological ordering of steps.
   * Throws `LoopDetectedError` (ExitCode.POLICY_CONFLICT = 10) on any cycle.
   */
  topologicalOrder(): string[] {
    const inDegree = new Map<string, number>();
    const dependents = new Map<string, string[]>();

    for (const id of this.steps.keys()) {
      inDegree.set(id, 0);
      dependents.set(id, []);
    }

    for (const step of this.steps.values()) {
      for (const dep of step.dependsOn ?? []) {
        if (!this.steps.has(dep)) {
          throw new ConfigError(
            `Workflow step '${step.id}' depends on unknown step '${dep}'.`,
            { code: "ONECH_WORKFLOW_UNKNOWN_DEPENDENCY" },
          );
        }
        inDegree.set(step.id, (inDegree.get(step.id) ?? 0) + 1);
        dependents.get(dep)!.push(step.id);
      }
    }

    const ready: string[] = [];
    for (const [id, degree] of inDegree.entries()) {
      if (degree === 0) {
        ready.push(id);
      }
    }
    ready.sort();

    const order: string[] = [];
    while (ready.length > 0) {
      const current = ready.shift()!;
      order.push(current);
      const nextIds = [...(dependents.get(current) ?? [])].sort();
      for (const next of nextIds) {
        const updated = (inDegree.get(next) ?? 0) - 1;
        inDegree.set(next, updated);
        if (updated === 0) {
          ready.push(next);
          ready.sort();
        }
      }
    }

    if (order.length !== this.steps.size) {
      throw new LoopDetectedError(
        "Cyclic workflow DAG detected; unbounded workflows are forbidden.",
        {
          code: "ONECH_LOOP_DETECTED",
          remediation: "Remove cyclic dependencies so the workflow forms a bounded DAG.",
        },
      );
    }

    return order;
  }

  async run(initial: {
    runId: string;
    tenantId: string;
    payload: T;
  }): Promise<StepEnvelope<T>> {
    const tenantId = assertValidTenantId(initial.tenantId);
    const order = this.topologicalOrder();

    let envelope: StepEnvelope<T> = {
      runId: initial.runId,
      tenantId,
      hopCount: 0,
      costUsd: 0,
      payload: initial.payload,
      trace: [],
    };

    for (const stepId of order) {
      const nextHop = envelope.hopCount + 1;
      if (nextHop > this.maxHops) {
        throw new MaxHopsExceededError(
          `Workflow exceeded maxHops=${this.maxHops} before executing step '${stepId}'.`,
          { code: "ONECH_MAX_HOPS_EXCEEDED" },
        );
      }

      const step = this.steps.get(stepId)!;
      const result = await step.handler({
        ...envelope,
        hopCount: nextHop,
        trace: [...envelope.trace],
      });

      const stepCost = result.costUsd ?? 0;
      const nextCost = envelope.costUsd + stepCost;
      if (nextCost > this.maxCostUsd) {
        throw new QuotaExceededError(
          `Workflow cost circuit breaker tripped at step '${stepId}': ${nextCost.toFixed(4)} > ${this.maxCostUsd.toFixed(4)} USD.`,
          { code: "ONECH_WORKFLOW_COST_EXCEEDED" },
        );
      }

      envelope = {
        runId: envelope.runId,
        tenantId: envelope.tenantId,
        hopCount: nextHop,
        costUsd: nextCost,
        payload: result.payload,
        trace: [...envelope.trace, stepId],
      };
    }

    return envelope;
  }
}
