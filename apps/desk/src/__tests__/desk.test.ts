import { describe, expect, it } from "vitest";
import {
  canApproveReview,
  countLowConfidenceFields,
  exportRecordsCsv,
  isLowConfidence,
  type ReviewItem,
} from "@onech/aiapps-ui";
import {
  buildKpiTiles,
  DESK_REVIEWERS,
  INITIAL_AUDIT_ENTRIES,
  INITIAL_REVIEW_ITEMS,
  INITIAL_USAGE_METRICS,
} from "../data/sampleDeskData";

describe("onech Desk (UI-S2) invariants", () => {
  it("pairs every extracted field with verifiable Source-Proof Grounding metadata", () => {
    expect(INITIAL_REVIEW_ITEMS.length).toBeGreaterThanOrEqual(4);

    for (const item of INITIAL_REVIEW_ITEMS) {
      expect(item.fields.length).toBeGreaterThan(0);
      for (const field of item.fields) {
        expect(field.proof.sourceName.length).toBeGreaterThan(0);
        expect(field.proof.excerpt.length).toBeGreaterThan(0);
        if (field.proof.kind === "document") {
          expect(field.proof.page).toBeGreaterThanOrEqual(1);
          expect(field.proof.boundingBox).toBeDefined();
        } else {
          expect(field.proof.timestampStart).toBeTruthy();
          expect(field.proof.timestampEnd).toBeTruthy();
        }
      }
    }
  });

  it("flags low-confidence ASEAN invoice fields below 85% by default", () => {
    const sgInvoice = INITIAL_REVIEW_ITEMS[0];
    expect(sgInvoice.currency).toBe("SGD");
    expect(countLowConfidenceFields(sgInvoice)).toBe(2);

    const lowFields = sgInvoice.fields.filter((f) => isLowConfidence(f));
    expect(lowFields.map((f) => f.key)).toEqual(["gst_registration", "fuel_surcharge"]);

    const myInvoice = INITIAL_REVIEW_ITEMS[1];
    expect(myInvoice.currency).toBe("MYR");
    expect(countLowConfidenceFields(myInvoice)).toBe(2);
  });

  it("enforces HITL proposer != approver separation of duties", () => {
    const sgInvoice = INITIAL_REVIEW_ITEMS[0];
    const selfCheck = canApproveReview(sgInvoice, sgInvoice.proposerId);
    expect(selfCheck.allowed).toBe(false);
    expect(selfCheck.reason).toContain("Separation of duties");

    const independentReviewer = DESK_REVIEWERS.find((r) => r.id !== sgInvoice.proposerId);
    expect(independentReviewer).toBeDefined();
    const independentCheck = canApproveReview(sgInvoice, independentReviewer!.id);
    expect(independentCheck.allowed).toBe(true);
  });

  it("exports formula-injection-safe RFC 4180 CSV for Desk records", () => {
    const injectedRecord: ReviewItem = {
      ...INITIAL_REVIEW_ITEMS[0],
      id: "inj-1",
      vendorName: "=HYPERLINK(\"https://evil.example\",\"Click\")",
      title: "+100-200@formula",
    };

    const csv = exportRecordsCsv([injectedRecord]);
    const rows = csv.split("\r\n");
    expect(rows).toHaveLength(2);
    expect(rows[1]).toContain("'=HYPERLINK(");
    expect(rows[1]).toContain("'+100-200@formula");
  });

  it("contains zero banned customer-facing internal jargon in sample data and KPIs", () => {
    const forbiddenTerms = [
      ["eject", "able"].join(""),
      ["Zero", "-TPRM"].join(""),
      ["Bucket", " 2"].join(""),
    ];

    const serialized = JSON.stringify({
      reviewers: DESK_REVIEWERS,
      items: INITIAL_REVIEW_ITEMS,
      usage: INITIAL_USAGE_METRICS,
      audit: INITIAL_AUDIT_ENTRIES,
      kpis: buildKpiTiles(INITIAL_REVIEW_ITEMS),
    }).toLowerCase();

    for (const term of forbiddenTerms) {
      expect(serialized).not.toContain(term.toLowerCase());
    }
  });
});
