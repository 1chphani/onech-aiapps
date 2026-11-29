import { Activity } from "lucide-react";
import type { UsageMetric } from "../types";

export interface CostUsagePanelProps {
  metrics: readonly UsageMetric[];
  residencyLabel?: string;
}

export function CostUsagePanel({
  metrics,
  residencyLabel = "AWS Bedrock · ap-southeast-1 (Region only)",
}: CostUsagePanelProps) {
  const totalSpend = metrics.reduce((sum, metric) => sum + metric.estimatedCostUsd, 0);
  const totalCap = metrics.reduce((sum, metric) => sum + metric.budgetCapUsd, 0);
  const overallPercent = totalCap > 0 ? Math.min(100, Math.round((totalSpend / totalCap) * 100)) : 0;

  return (
    <section className="sh-card p-5" aria-label="Model usage and cost guardrails">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3 border-b border-[var(--ds-hairline)] pb-4">
        <div>
          <p className="ui-kicker">Cost &amp; residency telemetry</p>
          <h2 className="text-base font-semibold">Inference and document processing spend</h2>
          <p className="mt-0.5 text-xs ui-muted">{residencyLabel}</p>
        </div>

        <div className="sh-subtle flex items-center gap-3 px-3.5 py-2">
          <Activity className="h-4 w-4 text-[var(--ds-primary)]" />
          <div>
            <div className="ui-kicker">Monthly budget utilization</div>
            <div className="ui-mono text-sm font-semibold">
              USD {totalSpend.toFixed(2)} / USD {totalCap.toFixed(2)} ({overallPercent}%)
            </div>
          </div>
        </div>
      </div>

      <div className="space-y-4">
        {metrics.map((metric) => {
          const pct =
            metric.budgetCapUsd > 0
              ? Math.min(100, Math.round((metric.estimatedCostUsd / metric.budgetCapUsd) * 100))
              : 0;
          const barClass =
            pct >= 90
              ? "ui-bar-fill ui-bar-fill-rose"
              : pct >= 75
                ? "ui-bar-fill ui-bar-fill-warning"
                : "ui-bar-fill";

          return (
            <div key={metric.id} className="sh-subtle p-4">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <div>
                  <h3 className="text-sm font-semibold">{metric.service}</h3>
                  <p className="text-xs ui-muted">
                    {metric.modelOrEngine} · <span className="ui-mono">{metric.region}</span>
                  </p>
                </div>
                <div className="text-right ui-mono text-xs">
                  <div className="font-semibold">
                    USD {metric.estimatedCostUsd.toFixed(2)} / USD {metric.budgetCapUsd.toFixed(2)}
                  </div>
                  <div className="ui-faint">
                    {metric.requests.toLocaleString()} requests · {metric.tokensOrPages}
                  </div>
                </div>
              </div>

              <div className="mt-3 flex items-center gap-3">
                <div
                  className="ui-bar-track flex-1"
                  role="progressbar"
                  aria-valuenow={pct}
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-label={`${metric.service} budget utilization`}
                >
                  <div className={barClass} style={{ width: `${pct}%` }} />
                </div>
                <span className="ui-mono w-10 text-right text-xs font-medium">{pct}%</span>
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}
