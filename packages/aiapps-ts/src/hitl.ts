import { randomUUID } from "node:crypto";
import { assertValidTenantId } from "./db.js";
import { ConfigError, ExitCode, OnechError, PolicyViolationError } from "./errors.js";

export type DecisionKind = "approve" | "edit" | "reject";
export type ReviewStatus = "pending" | "approved" | "rejected";

export interface FieldDiff {
  field: string;
  before: unknown;
  after: unknown;
}

export interface ReviewDecision {
  approverId: string;
  decision: DecisionKind;
  diffs: readonly FieldDiff[];
  comment?: string;
  decidedAt: string;
}

export interface ReviewTask {
  reviewId: string;
  tenantId: string;
  documentId: string;
  proposerId: string;
  fields: Record<string, unknown>;
  quorum: number;
  status: ReviewStatus;
  approvers: string[];
  decisions: ReviewDecision[];
  createdAt: string;
  updatedAt: string;
}

export interface CreateReviewInput {
  tenantId: string;
  documentId: string;
  proposerId: string;
  fields: Record<string, unknown>;
  quorum?: number;
  reviewId?: string;
}

export interface SubmitDecisionInput {
  tenantId: string;
  reviewId: string;
  approverId: string;
  decision: DecisionKind;
  editedFields?: Record<string, unknown>;
  comment?: string;
}

/**
 * Tenant-isolated HITL review queue enforcing segregation of duties (`proposerId !== approverId`),
 * quorum checks, and deterministic field-diff audit trails.
 */
export class HitlQueue {
  private readonly tasks = new Map<string, ReviewTask>();

  private key(tenantId: string, reviewId: string): string {
    return `${tenantId}::${reviewId}`;
  }

  createReview(input: CreateReviewInput): ReviewTask {
    const tenantId = assertValidTenantId(input.tenantId);
    const proposerId = input.proposerId.trim();
    const documentId = input.documentId.trim();
    const quorum = input.quorum ?? 1;

    if (!proposerId) {
      throw new ConfigError("proposerId must be a non-empty string.", {
        code: "ONECH_HITL_PROPOSER_REQUIRED",
      });
    }
    if (!documentId) {
      throw new ConfigError("documentId must be a non-empty string.", {
        code: "ONECH_HITL_DOCUMENT_REQUIRED",
      });
    }
    if (!Number.isInteger(quorum) || quorum < 1) {
      throw new ConfigError("quorum must be an integer >= 1.", {
        code: "ONECH_HITL_QUORUM_INVALID",
      });
    }

    const now = new Date().toISOString();
    const task: ReviewTask = {
      reviewId: input.reviewId ?? randomUUID(),
      tenantId,
      documentId,
      proposerId,
      fields: structuredClone(input.fields),
      quorum,
      status: "pending",
      approvers: [],
      decisions: [],
      createdAt: now,
      updatedAt: now,
    };

    this.tasks.set(this.key(tenantId, task.reviewId), task);
    return structuredClone(task);
  }

  getReview(tenantId: string, reviewId: string): ReviewTask | undefined {
    const validTenantId = assertValidTenantId(tenantId);
    const task = this.tasks.get(this.key(validTenantId, reviewId));
    return task ? structuredClone(task) : undefined;
  }

  listPending(tenantId: string): ReviewTask[] {
    const validTenantId = assertValidTenantId(tenantId);
    const result: ReviewTask[] = [];
    for (const task of this.tasks.values()) {
      if (task.tenantId === validTenantId && task.status === "pending") {
        result.push(structuredClone(task));
      }
    }
    return result;
  }

  submitDecision(input: SubmitDecisionInput): ReviewTask {
    const tenantId = assertValidTenantId(input.tenantId);
    const approverId = input.approverId.trim();

    if (!approverId) {
      throw new ConfigError("approverId must be a non-empty string.", {
        code: "ONECH_HITL_APPROVER_REQUIRED",
      });
    }

    const task = this.tasks.get(this.key(tenantId, input.reviewId));
    if (!task) {
      throw new OnechError(
        `Review task '${input.reviewId}' not found for tenant '${tenantId}'.`,
        {
          code: "ONECH_HITL_NOT_FOUND",
          exitCode: ExitCode.NOT_FOUND,
        },
      );
    }

    // Segregation of duties: proposer cannot approve/edit/reject their own proposal (case-insensitive)
    const normalizedApprover = approverId.toLowerCase();
    if (task.proposerId.toLowerCase() === normalizedApprover) {
      throw new PolicyViolationError(
        `Self-approval forbidden: approver '${approverId}' cannot decide on proposal created by the same principal.`,
        {
          code: "ONECH_HITL_SELF_APPROVAL_FORBIDDEN",
          remediation: "Assign an independent reviewer (proposerId !== approverId).",
        },
      );
    }

    if (task.status !== "pending") {
      throw new PolicyViolationError(
        `Review task '${task.reviewId}' is already finalized with status '${task.status}'.`,
        { code: "ONECH_HITL_ALREADY_FINALIZED" },
      );
    }

    if (task.approvers.some((existing) => existing.toLowerCase() === normalizedApprover)) {
      throw new PolicyViolationError(
        `Reviewer '${approverId}' has already submitted a decision for '${task.reviewId}'.`,
        { code: "ONECH_HITL_DUPLICATE_APPROVER" },
      );
    }

    const diffs: FieldDiff[] = [];
    if (input.editedFields) {
      for (const field of Object.keys(input.editedFields).sort()) {
        const before = task.fields[field];
        const after = input.editedFields[field];
        if (JSON.stringify(before) !== JSON.stringify(after)) {
          diffs.push({ field, before, after });
          task.fields[field] = structuredClone(after);
        }
      }
    }

    const now = new Date().toISOString();
    task.decisions.push({
      approverId,
      decision: input.decision,
      diffs,
      comment: input.comment,
      decidedAt: now,
    });
    task.updatedAt = now;

    if (input.decision === "reject") {
      task.status = "rejected";
    } else {
      task.approvers.push(approverId);
      if (task.approvers.length >= task.quorum) {
        task.status = "approved";
      }
    }

    return structuredClone(task);
  }
}
