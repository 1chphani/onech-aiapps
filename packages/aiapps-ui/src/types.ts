export type ReviewStatus = "pending_review" | "approved" | "rejected" | "escalated";

export type SourceProofKind = "document" | "audio";

export interface BoundingBox {
  /** Left offset in percentage (0-100) relative to page canvas. */
  x: number;
  /** Top offset in percentage (0-100) relative to page canvas. */
  y: number;
  /** Box width in percentage (0-100). */
  width: number;
  /** Box height in percentage (0-100). */
  height: number;
}

export interface SourceProof {
  id: string;
  kind: SourceProofKind;
  sourceName: string;
  page?: number;
  boundingBox?: BoundingBox;
  timestampStart?: string;
  timestampEnd?: string;
  excerpt: string;
  documentLines?: string[];
}

export interface ExtractedField {
  id: string;
  key: string;
  label: string;
  value: string;
  originalValue?: string;
  confidence: number;
  currency?: string;
  edited?: boolean;
  proof: SourceProof;
}

export interface ReviewItem {
  id: string;
  referenceCode: string;
  title: string;
  vendorName: string;
  country: string;
  currency: string;
  totalAmount: string;
  documentType: string;
  submittedAt: string;
  proposerId: string;
  proposerName: string;
  status: ReviewStatus;
  fields: ExtractedField[];
  reviewerId?: string;
  reviewerName?: string;
  reviewedAt?: string;
  decisionNote?: string;
}

export type SemanticTone = "sky" | "mint" | "orange" | "rose";

export interface KpiTileData {
  id: string;
  label: string;
  value: string;
  delta?: string;
  tone?: SemanticTone;
  helperText?: string;
}

export interface UsageMetric {
  id: string;
  service: string;
  region: string;
  modelOrEngine: string;
  requests: number;
  tokensOrPages: string;
  estimatedCostUsd: number;
  budgetCapUsd: number;
}

export type AuditOutcome = "allowed" | "blocked" | "updated";

export interface AuditEntry {
  id: string;
  timestamp: string;
  actorId: string;
  actorName: string;
  action: string;
  targetId: string;
  summary: string;
  outcome: AuditOutcome;
}

export interface ReviewDecision {
  itemId: string;
  decision: "approved" | "rejected";
  reviewerId: string;
  reviewerName: string;
  note: string;
  editedFields: Record<string, string>;
  decidedAt: string;
}
