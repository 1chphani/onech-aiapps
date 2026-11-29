import { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  FileText,
  ShieldAlert,
  Volume2,
  XCircle,
} from "lucide-react";
import type { ExtractedField, ReviewDecision, ReviewItem } from "../types";
import {
  canApproveReview,
  countLowConfidenceFields,
  DEFAULT_LOW_CONFIDENCE_THRESHOLD,
  isLowConfidence,
} from "../lib/deskLogic";

export interface HitlReviewEditorProps {
  item: ReviewItem;
  currentReviewerId: string;
  currentReviewerName: string;
  onSubmitDecision: (decision: ReviewDecision) => void;
  confidenceThreshold?: number;
  defaultHighlightLowConfidence?: boolean;
}

export function HitlReviewEditor({
  item,
  currentReviewerId,
  currentReviewerName,
  onSubmitDecision,
  confidenceThreshold = DEFAULT_LOW_CONFIDENCE_THRESHOLD,
  defaultHighlightLowConfidence = true,
}: HitlReviewEditorProps) {
  const [highlightLowConfidence, setHighlightLowConfidence] = useState(
    defaultHighlightLowConfidence,
  );
  const [activeFieldId, setActiveFieldId] = useState<string>(() => {
    const firstLow = item.fields.find((field) => isLowConfidence(field, confidenceThreshold));
    return firstLow?.id ?? item.fields[0]?.id ?? "";
  });
  const [draftValues, setDraftValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(item.fields.map((field) => [field.id, field.value])),
  );
  const [decisionNote, setDecisionNote] = useState(item.decisionNote ?? "");

  useEffect(() => {
    const firstLow = item.fields.find((field) => isLowConfidence(field, confidenceThreshold));
    setActiveFieldId(firstLow?.id ?? item.fields[0]?.id ?? "");
    setDraftValues(Object.fromEntries(item.fields.map((field) => [field.id, field.value])));
    setDecisionNote(item.decisionNote ?? "");
  }, [item, confidenceThreshold]);

  const approvalCheck = useMemo(
    () => canApproveReview(item, currentReviewerId),
    [item, currentReviewerId],
  );

  const lowConfidenceCount = useMemo(
    () => countLowConfidenceFields(item, confidenceThreshold),
    [item, confidenceThreshold],
  );

  const activeField: ExtractedField | undefined = useMemo(
    () => item.fields.find((field) => field.id === activeFieldId) ?? item.fields[0],
    [item.fields, activeFieldId],
  );

  function collectEditedFields(): Record<string, string> {
    const edits: Record<string, string> = {};
    for (const field of item.fields) {
      const nextValue = draftValues[field.id] ?? field.value;
      if (nextValue !== field.value) {
        edits[field.id] = nextValue;
      }
    }
    return edits;
  }

  function handleApprove() {
    if (!approvalCheck.allowed) {
      return;
    }
    onSubmitDecision({
      itemId: item.id,
      decision: "approved",
      reviewerId: currentReviewerId,
      reviewerName: currentReviewerName,
      note: decisionNote.trim(),
      editedFields: collectEditedFields(),
      decidedAt: new Date().toISOString(),
    });
  }

  function handleReject() {
    onSubmitDecision({
      itemId: item.id,
      decision: "rejected",
      reviewerId: currentReviewerId,
      reviewerName: currentReviewerName,
      note: decisionNote.trim() || "Rejected during human review.",
      editedFields: collectEditedFields(),
      decidedAt: new Date().toISOString(),
    });
  }

  const activeProof = activeField?.proof;
  const activeFieldIsLow = activeField ? isLowConfidence(activeField, confidenceThreshold) : false;

  return (
    <section className="sh-card p-5" aria-label={`Review workspace for ${item.referenceCode}`}>
      <div className="mb-4 flex flex-wrap items-start justify-between gap-4 border-b border-[var(--ds-hairline)] pb-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="ui-kicker">Source-proof grounding</span>
            <span className="ui-mono text-xs font-semibold">{item.referenceCode}</span>
            <span className="sh-badge sh-badge-sky px-2 py-0.5 text-[11px]">
              {item.documentType}
            </span>
          </div>
          <h2 className="mt-1 text-lg font-semibold">
            {item.vendorName} — {item.title}
          </h2>
          <p className="mt-0.5 text-xs ui-muted">
            Proposed by <strong className="font-medium">{item.proposerName}</strong> (
            <span className="ui-mono">{item.proposerId}</span>) · Total{" "}
            <span className="ui-mono font-semibold">
              {item.currency} {item.totalAmount}
            </span>
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            aria-pressed={highlightLowConfidence}
            onClick={() => setHighlightLowConfidence((prev) => !prev)}
            className="sh-chip inline-flex items-center gap-2 px-3 py-1.5 text-xs"
          >
            <AlertTriangle className="h-3.5 w-3.5" />
            <span>
              Highlight low-confidence ({lowConfidenceCount})
            </span>
          </button>
        </div>
      </div>

      {!approvalCheck.allowed ? (
        <div
          role="alert"
          className="sh-notice sh-notice-rose mb-4 flex items-start gap-3 px-4 py-3 text-sm"
        >
          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
          <div>
            <p className="font-semibold">Approval blocked: proposer cannot approve own item</p>
            <p className="text-xs opacity-90">{approvalCheck.reason}</p>
          </div>
        </div>
      ) : null}

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* Left pane: Extracted fields with inline editing & low-confidence amber highlighting */}
        <div className="space-y-2.5 lg:col-span-6">
          <div className="flex items-center justify-between">
            <p className="ui-kicker">Extracted fields ({item.fields.length})</p>
            <p className="text-xs ui-faint">
              Select a field to inspect paired source proof
            </p>
          </div>

          {item.fields.map((field) => {
            const lowConf = isLowConfidence(field, confidenceThreshold);
            const highlighted = highlightLowConfidence && lowConf;
            const selected = field.id === activeField?.id;
            const currentValue = draftValues[field.id] ?? field.value;
            const isModified = currentValue !== field.value;

            return (
              <div
                key={field.id}
                onClick={() => setActiveFieldId(field.id)}
                className={[
                  "ui-field-row cursor-pointer p-3",
                  highlighted ? "ui-field-row-low-confidence" : "",
                  selected ? "ui-field-row-active" : "",
                ]
                  .filter(Boolean)
                  .join(" ")}
                data-low-confidence={lowConf ? "true" : "false"}
                data-highlighted={highlighted ? "true" : "false"}
              >
                <div className="mb-1.5 flex items-center justify-between gap-2">
                  <label
                    htmlFor={`field-input-${field.id}`}
                    className="text-xs font-semibold"
                  >
                    {field.label}
                  </label>
                  <div className="flex items-center gap-1.5">
                    {isModified ? (
                      <span className="sh-badge sh-badge-sky px-2 py-0.5 text-[11px]">
                        Edited
                      </span>
                    ) : null}
                    <span
                      className={`sh-badge px-2 py-0.5 text-[11px] ui-mono ${
                        lowConf ? "sh-badge-warning" : "sh-badge-mint"
                      }`}
                    >
                      {Math.round(field.confidence * 100)}%
                    </span>
                  </div>
                </div>

                <input
                  id={`field-input-${field.id}`}
                  type="text"
                  value={currentValue}
                  onFocus={() => setActiveFieldId(field.id)}
                  onChange={(event) =>
                    setDraftValues((prev) => ({
                      ...prev,
                      [field.id]: event.target.value,
                    }))
                  }
                  className="sh-input ui-mono text-xs"
                />

                <div className="mt-1.5 flex items-center justify-between text-[11px] ui-muted">
                  <span>
                    Source: {field.proof.sourceName}
                    {field.proof.kind === "document" && field.proof.page
                      ? ` · Page ${field.proof.page}`
                      : ""}
                    {field.proof.kind === "audio" && field.proof.timestampStart
                      ? ` · ${field.proof.timestampStart}–${field.proof.timestampEnd ?? ""}`
                      : ""}
                  </span>
                  {lowConf ? (
                    <span className="font-semibold text-[var(--ds-warning-fg)]">
                      Verify against proof
                    </span>
                  ) : null}
                </div>
              </div>
            );
          })}
        </div>

        {/* Right pane: Paired visual/audio Source Proof */}
        <div className="flex flex-col gap-3 lg:col-span-6">
          <div className="flex items-center justify-between">
            <p className="ui-kicker">Paired source proof</p>
            {activeProof ? (
              <span className="ui-mono text-xs ui-faint">{activeProof.sourceName}</span>
            ) : null}
          </div>

          {activeField && activeProof ? (
            <div className="sh-subtle flex flex-1 flex-col gap-4 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--ds-hairline)] pb-3">
                <div className="flex items-center gap-2 text-sm font-semibold">
                  {activeProof.kind === "audio" ? (
                    <Volume2 className="h-4 w-4 text-[var(--ds-primary)]" />
                  ) : (
                    <FileText className="h-4 w-4 text-[var(--ds-primary)]" />
                  )}
                  <span>{activeField.label}</span>
                </div>
                <span
                  className={`sh-badge px-2.5 py-0.5 text-xs ui-mono ${
                    activeFieldIsLow ? "sh-badge-warning" : "sh-badge-mint"
                  }`}
                >
                  {activeProof.kind === "audio"
                    ? `Audio ${activeProof.timestampStart ?? "00:00"} – ${activeProof.timestampEnd ?? "00:00"}`
                    : `Page ${activeProof.page ?? 1}`}
                </span>
              </div>

              {activeProof.kind === "document" ? (
                <div
                  className="ui-proof-canvas"
                  role="region"
                  aria-label="Document visual proof canvas"
                >
                  <div className="space-y-2 text-xs ui-mono ui-muted">
                    {(activeProof.documentLines ?? [activeProof.excerpt]).map((line, idx) => (
                      <div key={idx} className="leading-relaxed">
                        {line}
                      </div>
                    ))}
                  </div>
                  {activeProof.boundingBox ? (
                    <div
                      role="img"
                      className={`ui-proof-bbox ${
                        activeFieldIsLow ? "ui-proof-bbox-warning" : ""
                      }`}
                      style={{
                        left: `${activeProof.boundingBox.x}%`,
                        top: `${activeProof.boundingBox.y}%`,
                        width: `${activeProof.boundingBox.width}%`,
                        height: `${activeProof.boundingBox.height}%`,
                      }}
                      aria-label={`Highlighted source region on page ${activeProof.page ?? 1}`}
                    />
                  ) : null}
                </div>
              ) : (
                <div className="sh-notice sh-notice-sky p-4">
                  <p className="ui-kicker mb-1">Audio transcript excerpt</p>
                  <p className="text-sm italic">“{activeProof.excerpt}”</p>
                  <p className="mt-2 ui-mono text-xs ui-muted">
                    Timestamp window: {activeProof.timestampStart} – {activeProof.timestampEnd}
                  </p>
                </div>
              )}

              <div
                className={`sh-notice p-3.5 text-xs ${
                  activeFieldIsLow ? "sh-notice-warning" : "sh-notice-mint"
                }`}
              >
                <p className="ui-kicker mb-1">Matched verbatim evidence</p>
                <p className="ui-mono font-medium">{activeProof.excerpt}</p>
              </div>
            </div>
          ) : (
            <div className="sh-subtle p-6 text-sm ui-muted">
              Select an extracted field to inspect its source proof.
            </div>
          )}

          {/* Decision controls */}
          <div className="sh-subtle space-y-3 p-4">
            <div>
              <label htmlFor="hitl-decision-note" className="ui-kicker mb-1 block">
                Reviewer note (recorded in audit trail)
              </label>
              <textarea
                id="hitl-decision-note"
                rows={2}
                value={decisionNote}
                onChange={(event) => setDecisionNote(event.target.value)}
                placeholder="Document any manual correction or approval rationale..."
                className="sh-input"
              />
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="text-xs ui-muted">
                Active reviewer: <strong className="font-medium">{currentReviewerName}</strong> (
                <span className="ui-mono">{currentReviewerId}</span>)
              </p>

              <div className="flex items-center gap-2.5">
                <button
                  type="button"
                  onClick={handleReject}
                  className="sh-btn-outline inline-flex items-center gap-1.5 px-3.5 py-2 text-xs"
                >
                  <XCircle className="h-3.5 w-3.5 text-[var(--ds-rose-fg)]" />
                  <span>Reject item</span>
                </button>
                <button
                  type="button"
                  disabled={!approvalCheck.allowed}
                  onClick={handleApprove}
                  className="sh-btn-primary inline-flex items-center gap-1.5 px-4 py-2 text-xs"
                >
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  <span>Approve item</span>
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
