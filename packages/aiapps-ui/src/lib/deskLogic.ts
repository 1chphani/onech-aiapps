import type { ExtractedField, ReviewItem, ReviewStatus } from "../types";

export const DEFAULT_LOW_CONFIDENCE_THRESHOLD = 0.85;

/**
 * Returns true when an extracted field's confidence score falls strictly below the threshold.
 */
export function isLowConfidence(
  field: Pick<ExtractedField, "confidence">,
  threshold: number = DEFAULT_LOW_CONFIDENCE_THRESHOLD,
): boolean {
  return field.confidence < threshold;
}

/**
 * Counts how many extracted fields on a review item are below the confidence threshold.
 */
export function countLowConfidenceFields(
  item: Pick<ReviewItem, "fields">,
  threshold: number = DEFAULT_LOW_CONFIDENCE_THRESHOLD,
): number {
  return item.fields.reduce(
    (count, field) => (isLowConfidence(field, threshold) ? count + 1 : count),
    0,
  );
}

/**
 * Returns true if the review item contains at least one low-confidence field.
 */
export function hasLowConfidenceFields(
  item: Pick<ReviewItem, "fields">,
  threshold: number = DEFAULT_LOW_CONFIDENCE_THRESHOLD,
): boolean {
  return item.fields.some((field) => isLowConfidence(field, threshold));
}

export interface ApprovalEligibility {
  allowed: boolean;
  reason?: string;
}

/**
 * Enforces HITL separation of duties (proposer != approver).
 */
export function canApproveReview(
  item: Pick<ReviewItem, "proposerId">,
  reviewerId: string,
): ApprovalEligibility {
  const normalizedReviewer = reviewerId.trim();
  const normalizedProposer = item.proposerId.trim();

  if (!normalizedReviewer) {
    return {
      allowed: false,
      reason: "An authenticated reviewer identity is required to approve this item.",
    };
  }

  if (normalizedReviewer.toLowerCase() === normalizedProposer.toLowerCase()) {
    return {
      allowed: false,
      reason:
        "Separation of duties enforced: the proposer cannot approve their own submission. Switch to an independent reviewer.",
    };
  }

  return { allowed: true };
}

/**
 * Filters review records by free-text query, status, and low-confidence-only flag.
 */
export function filterRecords(
  items: readonly ReviewItem[],
  query: string,
  status: ReviewStatus | "all" = "all",
  lowConfidenceOnly: boolean = false,
  threshold: number = DEFAULT_LOW_CONFIDENCE_THRESHOLD,
): ReviewItem[] {
  const normalizedQuery = query.trim().toLowerCase();

  return items.filter((item) => {
    if (status !== "all" && item.status !== status) {
      return false;
    }

    if (lowConfidenceOnly && !hasLowConfidenceFields(item, threshold)) {
      return false;
    }

    if (!normalizedQuery) {
      return true;
    }

    const haystack = [
      item.referenceCode,
      item.title,
      item.vendorName,
      item.country,
      item.currency,
      item.totalAmount,
      item.documentType,
      item.proposerName,
      item.proposerId,
      ...item.fields.map((field) => `${field.label} ${field.value}`),
    ]
      .join(" ")
      .toLowerCase();

    return haystack.includes(normalizedQuery);
  });
}

const FORMULA_INJECTION_PREFIX = /^[=+\-@\t\r]/;

/**
 * Neutralizes spreadsheet formula injection (prefixing leading =, +, -, @, tab, CR with ')
 * and applies RFC 4180 CSV field escaping.
 */
export function sanitizeCsvCell(rawValue: string | number | null | undefined): string {
  const text = rawValue == null ? "" : String(rawValue);
  const trimmedLeading = text.replace(/^ +/, "");
  const neutralized =
    FORMULA_INJECTION_PREFIX.test(text) || FORMULA_INJECTION_PREFIX.test(trimmedLeading)
      ? `'${text}`
      : text;

  const needsQuoting = /[",\r\n]/.test(neutralized);
  if (!needsQuoting) {
    return neutralized;
  }

  return `"${neutralized.replace(/"/g, '""')}"`;
}

const CSV_HEADERS = [
  "Reference",
  "Title",
  "Vendor",
  "Country",
  "Currency",
  "Total Amount",
  "Document Type",
  "Status",
  "Proposer",
  "Low Confidence Fields",
  "Submitted At",
] as const;

/**
 * Exports review records as an RFC 4180 compliant CSV string with formula-injection neutralization.
 */
export function exportRecordsCsv(
  items: readonly ReviewItem[],
  threshold: number = DEFAULT_LOW_CONFIDENCE_THRESHOLD,
): string {
  const headerLine = CSV_HEADERS.map((cell) => sanitizeCsvCell(cell)).join(",");
  const rows = items.map((item) => {
    const cells = [
      item.referenceCode,
      item.title,
      item.vendorName,
      item.country,
      item.currency,
      item.totalAmount,
      item.documentType,
      item.status,
      `${item.proposerName} (${item.proposerId})`,
      countLowConfidenceFields(item, threshold),
      item.submittedAt,
    ];
    return cells.map((cell) => sanitizeCsvCell(cell)).join(",");
  });

  return [headerLine, ...rows].join("\r\n");
}
