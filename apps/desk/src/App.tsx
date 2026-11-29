import { useEffect, useMemo, useState } from "react";
import { UserCheck } from "lucide-react";
import {
  AppShell,
  AuditViewer,
  CostUsagePanel,
  HitlReviewEditor,
  KpiTiles,
  RecordsTable,
  type AuditEntry,
  type NavTabItem,
  type ReviewDecision,
  type ReviewItem,
} from "@onech/aiapps-ui";
import {
  buildKpiTiles,
  DESK_REVIEWERS,
  INITIAL_AUDIT_ENTRIES,
  INITIAL_REVIEW_ITEMS,
  INITIAL_USAGE_METRICS,
} from "./data/sampleDeskData";

type DeskTab = "queue" | "cost" | "audit";

export function App() {
  const [theme, setTheme] = useState<"light" | "dark">("light");
  const [activeTab, setActiveTab] = useState<DeskTab>("queue");
  const [items, setItems] = useState<ReviewItem[]>(() => [...INITIAL_REVIEW_ITEMS]);
  const [selectedItemId, setSelectedItemId] = useState<string>(INITIAL_REVIEW_ITEMS[0].id);
  const [reviewerId, setReviewerId] = useState<string>(DESK_REVIEWERS[0].id);
  const [auditEntries, setAuditEntries] = useState<AuditEntry[]>(() => [...INITIAL_AUDIT_ENTRIES]);
  const [statusBanner, setStatusBanner] = useState<string | null>(null);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  const activeReviewer = useMemo(
    () => DESK_REVIEWERS.find((r) => r.id === reviewerId) ?? DESK_REVIEWERS[0],
    [reviewerId],
  );

  const selectedItem = useMemo(
    () => items.find((item) => item.id === selectedItemId) ?? items[0],
    [items, selectedItemId],
  );

  const kpiTiles = useMemo(() => buildKpiTiles(items), [items]);

  const pendingCount = useMemo(
    () =>
      items.filter((item) => item.status === "pending_review" || item.status === "escalated")
        .length,
    [items],
  );

  const tabs: NavTabItem[] = [
    { id: "queue", label: "Review queue", badgeCount: pendingCount },
    { id: "cost", label: "Cost & usage" },
    { id: "audit", label: "Audit log", badgeCount: auditEntries.length },
  ];

  function handleDecision(decision: ReviewDecision) {
    const targetItem = items.find((item) => item.id === decision.itemId);
    if (!targetItem) {
      return;
    }

    setItems((prev) =>
      prev.map((item) => {
        if (item.id !== decision.itemId) {
          return item;
        }
        return {
          ...item,
          status: decision.decision,
          reviewerId: decision.reviewerId,
          reviewerName: decision.reviewerName,
          reviewedAt: decision.decidedAt,
          decisionNote: decision.note,
          fields: item.fields.map((field) => {
            const editedValue = decision.editedFields[field.id];
            if (editedValue === undefined) {
              return field;
            }
            return {
              ...field,
              originalValue: field.originalValue ?? field.value,
              value: editedValue,
              edited: true,
              confidence: 1.0,
            };
          }),
        };
      }),
    );

    const editedCount = Object.keys(decision.editedFields).length;
    const newAudit: AuditEntry = {
      id: `aud-${Date.now()}`,
      timestamp: decision.decidedAt,
      actorId: decision.reviewerId,
      actorName: decision.reviewerName,
      action: decision.decision === "approved" ? "HITL_APPROVE" : "HITL_REJECT",
      targetId: targetItem.referenceCode,
      summary: `${decision.decision === "approved" ? "Approved" : "Rejected"} ${targetItem.vendorName}${
        editedCount > 0 ? ` with ${editedCount} manual field correction(s)` : ""
      }.${decision.note ? ` Note: ${decision.note}` : ""}`,
      outcome: decision.decision === "approved" ? "allowed" : "updated",
    };

    setAuditEntries((prev) => [newAudit, ...prev]);
    setStatusBanner(
      `${targetItem.referenceCode} marked as ${decision.decision} by ${decision.reviewerName}.`,
    );
  }

  function handleExportCsv(csvContent: string, exportedCount: number) {
    if (typeof window !== "undefined" && typeof Blob !== "undefined") {
      const blob = new Blob([csvContent], { type: "text/csv;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = "onech-desk-ap-records.csv";
      link.click();
      URL.revokeObjectURL(url);
    }

    setAuditEntries((prev) => [
      {
        id: `aud-csv-${Date.now()}`,
        timestamp: new Date().toISOString(),
        actorId: activeReviewer.id,
        actorName: activeReviewer.name,
        action: "RECORDS_EXPORT_CSV",
        targetId: "QUEUE",
        summary: `Exported ${exportedCount} filtered record(s) with formula-safe CSV encoding.`,
        outcome: "allowed",
      },
      ...prev,
    ]);
    setStatusBanner(`Exported ${exportedCount} record(s) to CSV.`);
  }

  const headerActions = (
    <div className="flex items-center gap-2">
      <UserCheck className="h-4 w-4 ui-faint" aria-hidden="true" />
      <label htmlFor="desk-reviewer-switcher" className="ui-kicker whitespace-nowrap">
        Active reviewer
      </label>
      <select
        id="desk-reviewer-switcher"
        value={reviewerId}
        onChange={(event) => setReviewerId(event.target.value)}
        className="sh-input w-auto py-1 text-xs"
      >
        {DESK_REVIEWERS.map((reviewer) => (
          <option key={reviewer.id} value={reviewer.id}>
            {reviewer.name} ({reviewer.id})
          </option>
        ))}
      </select>
    </div>
  );

  return (
    <AppShell
      appName="onech Desk"
      subtitle="Back-office operations & source-grounded human review"
      regionLabel="ap-southeast-1"
      tabs={tabs}
      activeTab={activeTab}
      onSelectTab={(tabId) => setActiveTab(tabId as DeskTab)}
      theme={theme}
      onToggleTheme={() => setTheme((prev) => (prev === "light" ? "dark" : "light"))}
      headerActions={headerActions}
    >
      <div className="space-y-6">
        {statusBanner ? (
          <div
            role="status"
            className="sh-notice sh-notice-mint flex items-center justify-between px-4 py-2.5 text-xs"
          >
            <span>{statusBanner}</span>
            <button
              type="button"
              onClick={() => setStatusBanner(null)}
              className="sh-btn-outline px-2 py-0.5 text-[11px]"
            >
              Dismiss
            </button>
          </div>
        ) : null}

        <KpiTiles tiles={kpiTiles} />

        {activeTab === "queue" ? (
          <div className="space-y-6">
            <RecordsTable
              items={items}
              selectedItemId={selectedItem?.id}
              onSelectItem={(item) => setSelectedItemId(item.id)}
              onExportCsv={handleExportCsv}
            />

            {selectedItem ? (
              <HitlReviewEditor
                item={selectedItem}
                currentReviewerId={activeReviewer.id}
                currentReviewerName={activeReviewer.name}
                onSubmitDecision={handleDecision}
                defaultHighlightLowConfidence={true}
              />
            ) : null}
          </div>
        ) : null}

        {activeTab === "cost" ? (
          <CostUsagePanel metrics={INITIAL_USAGE_METRICS} />
        ) : null}

        {activeTab === "audit" ? <AuditViewer entries={auditEntries} /> : null}
      </div>
    </AppShell>
  );
}
