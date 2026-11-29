import { ShieldCheck } from "lucide-react";
import type { AuditEntry, AuditOutcome } from "../types";

export interface AuditViewerProps {
  entries: readonly AuditEntry[];
}

function outcomeBadgeClass(outcome: AuditOutcome): string {
  switch (outcome) {
    case "allowed":
      return "sh-badge sh-badge-mint";
    case "blocked":
      return "sh-badge sh-badge-rose";
    default:
      return "sh-badge sh-badge-sky";
  }
}

export function AuditViewer({ entries }: AuditViewerProps) {
  return (
    <section className="sh-card p-5" aria-label="Immutable audit trail">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="ui-kicker">Compliance log</p>
          <h2 className="text-base font-semibold">Human review &amp; policy enforcement events</h2>
        </div>

        <span className="sh-badge sh-badge-mint inline-flex items-center gap-1.5 px-2.5 py-1 text-xs">
          <ShieldCheck className="h-3.5 w-3.5" />
          <span>Append-only · {entries.length} events</span>
        </span>
      </div>

      <div className="overflow-x-auto border border-[var(--ds-hairline)]">
        <table className="ui-table">
          <thead>
            <tr>
              <th>Timestamp (UTC)</th>
              <th>Actor</th>
              <th>Action</th>
              <th>Target</th>
              <th>Outcome</th>
              <th>Summary</th>
            </tr>
          </thead>
          <tbody>
            {entries.length === 0 ? (
              <tr>
                <td colSpan={6} className="py-8 text-center text-sm ui-muted">
                  No audit events recorded yet.
                </td>
              </tr>
            ) : (
              entries.map((entry) => (
                <tr key={entry.id}>
                  <td className="ui-mono whitespace-nowrap text-xs ui-faint">
                    {entry.timestamp}
                  </td>
                  <td>
                    <div className="text-xs font-medium">{entry.actorName}</div>
                    <div className="ui-mono text-[11px] ui-faint">{entry.actorId}</div>
                  </td>
                  <td className="ui-mono text-xs font-medium">{entry.action}</td>
                  <td className="ui-mono text-xs">{entry.targetId}</td>
                  <td>
                    <span className={`${outcomeBadgeClass(entry.outcome)} inline-flex px-2.5 py-0.5 text-xs`}>
                      {entry.outcome}
                    </span>
                  </td>
                  <td className="text-xs ui-muted">{entry.summary}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
