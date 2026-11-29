import { describe, expect, it } from "vitest";
import {
  AppShell,
  AuditViewer,
  canApproveReview,
  CostUsagePanel,
  countLowConfidenceFields,
  exportRecordsCsv,
  filterRecords,
  HitlReviewEditor,
  isLowConfidence,
  KpiTiles,
  RecordsTable,
  sanitizeCsvCell,
  type ReviewItem,
} from "../index";

const SAMPLE_ITEMS: ReviewItem[] = [
  {
    id: "rec-1",
    referenceCode: "INV-SG-2026-0001",
    title: "Port Haulage Invoice",
    vendorName: "Keppel Freight, Pte Ltd",
    country: "SG",
    currency: "SGD",
    totalAmount: "12,500.00",
    documentType: "AP Invoice",
    submittedAt: "2026-11-29T08:15:00Z",
    proposerId: "ops.wei.lin",
    proposerName: "Wei Lin Tan",
    status: "pending_review",
    fields: [
      {
        id: "f-1",
        key: "gst_reg",
        label: "GST Registration No.",
        value: "201804921K",
        confidence: 0.72,
        proof: {
          id: "p-1",
          kind: "document",
          sourceName: "inv-sg-0001.pdf",
          page: 1,
          boundingBox: { x: 10, y: 20, width: 40, height: 10 },
          excerpt: "GST Reg No: 201804921K",
        },
      },
      {
        id: "f-2",
        key: "total",
        label: "Total Amount",
        value: "SGD 12,500.00",
        confidence: 0.97,
        proof: {
          id: "p-2",
          kind: "document",
          sourceName: "inv-sg-0001.pdf",
          page: 1,
          boundingBox: { x: 60, y: 80, width: 30, height: 10 },
          excerpt: "Grand Total: SGD 12,500.00",
        },
      },
    ],
  },
  {
    id: "rec-2",
    referenceCode: "INV-MY-2026-0002",
    title: "=CMD|' /C calc'!A0",
    vendorName: "+Malacca Precision \"Sdn Bhd\"",
    country: "MY",
    currency: "MYR",
    totalAmount: "9,400.00",
    documentType: "AP Invoice",
    submittedAt: "2026-11-29T09:00:00Z",
    proposerId: "ops.aisyah.rahman",
    proposerName: "Aisyah Rahman",
    status: "approved",
    fields: [
      {
        id: "f-3",
        key: "total",
        label: "Total Amount",
        value: "MYR 9,400.00",
        confidence: 0.95,
        proof: {
          id: "p-3",
          kind: "document",
          sourceName: "inv-my-0002.pdf",
          page: 1,
          excerpt: "Total Payable MYR 9,400.00",
        },
      },
    ],
  },
];

describe("@onech/aiapps-ui exports and deskLogic", () => {
  it("exports all shared Hexel components", () => {
    expect(typeof AppShell).toBe("function");
    expect(typeof RecordsTable).toBe("function");
    expect(typeof HitlReviewEditor).toBe("function");
    expect(typeof KpiTiles).toBe("function");
    expect(typeof CostUsagePanel).toBe("function");
    expect(typeof AuditViewer).toBe("function");
  });

  it("identifies low-confidence fields using default threshold 0.85", () => {
    expect(isLowConfidence({ confidence: 0.84 })).toBe(true);
    expect(isLowConfidence({ confidence: 0.85 })).toBe(false);
    expect(isLowConfidence({ confidence: 0.92 })).toBe(false);
    expect(isLowConfidence({ confidence: 0.92 }, 0.95)).toBe(true);
    expect(countLowConfidenceFields(SAMPLE_ITEMS[0])).toBe(1);
    expect(countLowConfidenceFields(SAMPLE_ITEMS[1])).toBe(0);
  });

  it("enforces HITL proposer != approver separation of duties", () => {
    const selfAttempt = canApproveReview(SAMPLE_ITEMS[0], "ops.wei.lin");
    expect(selfAttempt.allowed).toBe(false);
    expect(selfAttempt.reason).toContain("proposer cannot approve");

    const caseInsensitiveSelf = canApproveReview(SAMPLE_ITEMS[0], "OPS.WEI.LIN");
    expect(caseInsensitiveSelf.allowed).toBe(false);

    const emptyReviewer = canApproveReview(SAMPLE_ITEMS[0], "   ");
    expect(emptyReviewer.allowed).toBe(false);

    const independentReviewer = canApproveReview(SAMPLE_ITEMS[0], "ops.aisyah.rahman");
    expect(independentReviewer.allowed).toBe(true);
    expect(independentReviewer.reason).toBeUndefined();
  });

  it("filters records by query, status, and low-confidence-only flag", () => {
    expect(filterRecords(SAMPLE_ITEMS, "", "all", false)).toHaveLength(2);
    expect(filterRecords(SAMPLE_ITEMS, "Keppel", "all", false)).toHaveLength(1);
    expect(filterRecords(SAMPLE_ITEMS, "", "approved", false)).toHaveLength(1);
    expect(filterRecords(SAMPLE_ITEMS, "", "all", true)).toHaveLength(1);
    expect(filterRecords(SAMPLE_ITEMS, "", "approved", true)).toHaveLength(0);
  });

  it("neutralizes CSV formula injection and escapes RFC 4180 special characters", () => {
    expect(sanitizeCsvCell("=SUM(A1:A5)")).toBe("'=SUM(A1:A5)");
    expect(sanitizeCsvCell("+1234")).toBe("'+1234");
    expect(sanitizeCsvCell("-100")).toBe("'-100");
    expect(sanitizeCsvCell("@HYPERLINK(\"http://example.com\")")).toBe(
      "\"'@HYPERLINK(\"\"http://example.com\"\")\"",
    );
    expect(sanitizeCsvCell("Keppel Freight, Pte Ltd")).toBe('"Keppel Freight, Pte Ltd"');

    const csv = exportRecordsCsv(SAMPLE_ITEMS);
    const lines = csv.split("\r\n");
    expect(lines).toHaveLength(3);
    expect(lines[0]).toContain("Reference,Title,Vendor");
    expect(lines[1]).toContain('"Keppel Freight, Pte Ltd"');
    expect(lines[2]).toContain("'=CMD|' /C calc'!A0");
    expect(lines[2]).toContain("\"'+" + 'Malacca Precision ""Sdn Bhd"""');
  });
});
