import { randomUUID } from "node:crypto";
import { assertValidTenantId } from "./db.js";
import { ConfigError } from "./errors.js";

export const DEFAULT_REPLAY_KMS_KEY_ARN =
  "arn:aws:kms:ap-southeast-1:000000000000:alias/onech-feedback-replay";
export const DEFAULT_REPLAY_TTL_DAYS = 30;

export type FeedbackTier = 1 | 2 | 3;
export type FeedbackLabel = "pass" | "fail";

export interface RecordFeedbackInput {
  tenantId: string;
  traceId: string;
  subjectId?: string;
  signal: string;
  source: string;
  tier: FeedbackTier;
  label?: FeedbackLabel;
  score?: number;
  reasonCode?: string;
  payloadText?: string;
  kmsKeyArn?: string;
  ttlDays?: number;
}

export interface ReplayBufferEntry {
  eventId: string;
  tenantId: string;
  traceId: string;
  subjectId?: string;
  signal: string;
  source: string;
  tier: FeedbackTier;
  label?: FeedbackLabel;
  score?: number;
  reasonCode?: string;
  payloadText?: string;
  kmsKeyArn: string;
  ttlEpochS: number;
  createdAt: string;
}

/**
 * Zero-payload cadence report safe for Git PRs:
 * contains ONLY aggregate counts, rates, and traceId references (never payloadText or subjectId).
 */
export interface CadenceReport {
  tenantId: string;
  totalEvents: number;
  passCount: number;
  failCount: number;
  passRate: number | null;
  tierCounts: Record<FeedbackTier, number>;
  traceIds: string[];
  generatedAt: string;
}

export class FeedbackStore {
  private readonly entries: ReplayBufferEntry[] = [];
  private readonly defaultKmsKeyArn: string;
  private readonly defaultTtlDays: number;

  constructor(options?: { kmsKeyArn?: string; ttlDays?: number }) {
    this.defaultKmsKeyArn = options?.kmsKeyArn ?? DEFAULT_REPLAY_KMS_KEY_ARN;
    this.defaultTtlDays = options?.ttlDays ?? DEFAULT_REPLAY_TTL_DAYS;
  }

  record(input: RecordFeedbackInput): ReplayBufferEntry {
    const tenantId = assertValidTenantId(input.tenantId);
    const traceId = input.traceId.trim();
    if (!traceId) {
      throw new ConfigError("traceId must be a non-empty string.", {
        code: "ONECH_FEEDBACK_TRACE_REQUIRED",
      });
    }
    const ttlDays = input.ttlDays ?? this.defaultTtlDays;
    if (ttlDays < 1) {
      throw new ConfigError("ttlDays must be >= 1.", {
        code: "ONECH_FEEDBACK_TTL_INVALID",
      });
    }

    const nowMs = Date.now();
    const entry: ReplayBufferEntry = {
      eventId: randomUUID(),
      tenantId,
      traceId,
      subjectId: input.subjectId,
      signal: input.signal,
      source: input.source,
      tier: input.tier,
      label: input.label,
      score: input.score,
      reasonCode: input.reasonCode,
      payloadText: input.payloadText,
      kmsKeyArn: input.kmsKeyArn ?? this.defaultKmsKeyArn,
      ttlEpochS: Math.floor(nowMs / 1000) + ttlDays * 86_400,
      createdAt: new Date(nowMs).toISOString(),
    };

    this.entries.push(entry);
    return structuredClone(entry);
  }

  /**
   * Erases all replay buffer entries for `(tenantId, subjectId)` to satisfy PDPA/GDPR erasure.
   */
  deleteSubject(tenantId: string, subjectId: string): number {
    const validTenantId = assertValidTenantId(tenantId);
    let deleted = 0;
    for (let i = this.entries.length - 1; i >= 0; i -= 1) {
      const entry = this.entries[i];
      if (entry.tenantId === validTenantId && entry.subjectId === subjectId) {
        this.entries.splice(i, 1);
        deleted += 1;
      }
    }
    return deleted;
  }

  /**
   * Produces a zero-payload aggregate report safe for Git PRs (no payloadText, no subjectId).
   */
  cadenceReport(tenantId: string): CadenceReport {
    const validTenantId = assertValidTenantId(tenantId);
    const scoped = this.entries.filter((e) => e.tenantId === validTenantId);

    let passCount = 0;
    let failCount = 0;
    const tierCounts: Record<FeedbackTier, number> = { 1: 0, 2: 0, 3: 0 };
    const traceIdSet = new Set<string>();

    for (const entry of scoped) {
      tierCounts[entry.tier] += 1;
      traceIdSet.add(entry.traceId);
      if (entry.label === "pass") {
        passCount += 1;
      } else if (entry.label === "fail") {
        failCount += 1;
      }
    }

    const labeled = passCount + failCount;
    return {
      tenantId: validTenantId,
      totalEvents: scoped.length,
      passCount,
      failCount,
      passRate: labeled > 0 ? passCount / labeled : null,
      tierCounts,
      traceIds: [...traceIdSet].sort(),
      generatedAt: new Date().toISOString(),
    };
  }
}
