import { useMemo, useState } from "react";
import { AlertTriangle, Download, Search } from "lucide-react";
import type { ReviewItem, ReviewStatus } from "../types";
import {
  countLowConfidenceFields,
  DEFAULT_LOW_CONFIDENCE_THRESHOLD,
  exportRecordsCsv,
  filterRecords,
} from "../lib/deskLogic";

export interface RecordsTableProps {
  items: readonly ReviewItem[];
  selectedItemId?: string | null;
  onSelectItem: (item: ReviewItem) => void;
  onExportCsv?: (csvContent: string, exportedCount: number) => void;
  confidenceThreshold?: number;
  initialLowConfidenceOnly?: boolean;
}

const STATUS_LABELS: Record<ReviewStatus, string> = {
  pending_review: "Pending review",
  approved: "Approved",
  rejected: "Rejected",
  escalated: "Escalated",
};

function statusBadgeClass(status: ReviewStatus): string {
  switch (status) {
    case "approved":
      return "sh-badge sh-badge-mint";
    case "rejected":
      return "sh-badge sh-badge-rose";
    case "escalated":
      return "sh-badge sh-badge-orange";
    default:
      return "sh-badge sh-badge-sky";
  }
}

export function RecordsTable({
  items,
  selectedItemId,
  onSelectItem,
  onExportCsv,
  confidenceThreshold = DEFAULT_LOW_CONFIDENCE_THRESHOLD,
  initialLowConfidenceOnly = false,
}: RecordsTableProps) {
  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState<ReviewStatus | "all">("all");
  const [lowConfidenceOnly, setLowConfidenceOnly] = useState(initialLowConfidenceOnly);

  const filteredItems = useMemo(
    () => filterRecords(items, query, statusFilter, lowConfidenceOnly, confidenceThreshold),
    [items, query, statusFilter, lowConfidenceOnly, confidenceThreshold],
  );

  function handleExportCsv() {
    const csv = exportRecordsCsv(filteredItems, confidenceThreshold);
    if (onExportCsv) {
      onExportCsv(csv, filteredItems.length);
      return;
    }

    if (typeof window !== "undefined" && typeof Blob !== "undefined") {
      const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = "onech-desk-records.csv";
      link.click();
      URL.revokeObjectURL(url);
    }
  }

  return (
    <section className="sh-card p-5" aria-label="Review queue records">
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="ui-kicker">Operations queue</p>
          <h2 className="text-base font-semibold">Extracted documents awaiting review</h2>
        </div>

        <button
          type="button"
          onClick={handleExportCsv}
          className="sh-btn-outline inline-flex items-center gap-2 px-3.5 py-2 text-xs"
        >
          <Download className="h-3.5 w-3.5" />
          <span>Export CSV ({filteredItems.length})</span>
        </button>
      </div>

      <div className="mb-4 grid grid-cols-1 gap-3 md:grid-cols-12">
        <div className="relative md:col-span-5">
          <label htmlFor="desk-records-search" className="sr-only">
            Search records
          </label>
          <Search className="pointer-events-none absolute top-2.5 left-3 h-4 w-4 ui-faint" />
          <input
            id="desk-records-search"
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search reference, vendor, country, or extracted value..."
            className="sh-input"
            style={{ paddingLeft: "2.25rem" }}
          />
        </div>

        <div className="md:col-span-3">
          <label htmlFor="desk-status-filter" className="sr-only">
            Filter by status
          </label>
          <select
            id="desk-status-filter"
            value={statusFilter}
            onChange={(event) => setStatusFilter(event.target.value as ReviewStatus | "all")}
            className="sh-input"
          >
            <option value="all">All statuses</option>
            <option value="pending_review">Pending review</option>
            <option value="escalated">Escalated</option>
            <option value="approved">Approved</option>
            <option value="rejected">Rejected</option>
          </select>
        </div>

        <div className="flex items-center md:col-span-4">
          <button
            type="button"
            aria-pressed={lowConfidenceOnly}
            onClick={() => setLowConfidenceOnly((prev) => !prev)}
            className="sh-chip inline-flex w-full items-center justify-center gap-2 px-3 py-2 text-xs"
          >
            <AlertTriangle className="h-3.5 w-3.5" />
            <span>Low-confidence items only (&lt; {Math.round(confidenceThreshold * 100)}%)</span>
          </button>
        </div>
      </div>

      <div className="overflow-x-auto border border-[var(--ds-hairline)]">
        <table className="ui-table">
          <thead>
            <tr>
              <th>Reference</th>
              <th>Vendor &amp; document</th>
              <th>Amount</th>
              <th>Proposer</th>
              <th>Confidence flags</th>
              <th>Status</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            {filteredItems.length === 0 ? (
              <tr>
                <td colSpan={7} className="py-8 text-center text-sm ui-muted">
                  No records match the current filter criteria.
                </td>
              </tr>
            ) : (
              filteredItems.map((item) => {
                const lowCount = countLowConfidenceFields(item, confidenceThreshold);
                const isSelected = item.id === selectedItemId;

                return (
                  <tr
                    key={item.id}
                    className={isSelected ? "ui-subtle" : undefined}
                    onClick={() => onSelectItem(item)}
                  >
                    <td className="ui-mono text-xs font-semibold">{item.referenceCode}</td>
                    <td>
                      <div className="font-medium">{item.vendorName}</div>
                      <div className="text-xs ui-muted">
                        {item.title} · {item.country}
                      </div>
                    </td>
                    <td className="ui-mono whitespace-nowrap font-medium">
                      {item.currency} {item.totalAmount}
                    </td>
                    <td>
                      <div className="text-xs font-medium">{item.proposerName}</div>
                      <div className="ui-mono text-[11px] ui-faint">{item.proposerId}</div>
                    </td>
                    <td>
                      {lowCount > 0 ? (
                        <span className="sh-badge sh-badge-warning inline-flex items-center gap-1.5 px-2.5 py-0.5 text-xs font-medium">
                          <AlertTriangle className="h-3 w-3" />
                          <span>
                            {lowCount} low-confidence {lowCount === 1 ? "field" : "fields"}
                          </span>
                        </span>
                      ) : (
                        <span className="sh-badge sh-badge-mint inline-flex px-2.5 py-0.5 text-xs">
                          All verified
                        </span>
                      )}
                    </td>
                    <td>
                      <span className={`${statusBadgeClass(item.status)} inline-flex px-2.5 py-0.5 text-xs`}>
                        {STATUS_LABELS[item.status]}
                      </span>
                    </td>
                    <td>
                      <button
                        type="button"
                        onClick={(event) => {
                          event.stopPropagation();
                          onSelectItem(item);
                        }}
                        className="sh-btn-outline px-3 py-1 text-xs"
                      >
                        {isSelected ? "Reviewing" : "Open"}
                      </button>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
