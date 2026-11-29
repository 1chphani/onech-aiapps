import { useMemo, useState } from "react";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  FileJson,
  Upload,
} from "lucide-react";
import {
  type DependencyOwner,
  type DependencyPhase,
  type DepsGraph,
  type DriftKind,
  type StateEnvelope,
  type ValidationIssue,
  validateDeps,
  validateState,
} from "../lib/contracts";
import { SAMPLE_DEPS_GRAPH, SAMPLE_STATE_ENVELOPE } from "../lib/presets";
import {
  DRIFT_DIMENSIONS,
  calculateReadiness,
  summarizeDrift,
} from "../lib/readiness";

interface ReadinessViewerProps {
  onNotify: (message: string) => void;
}

export function ReadinessViewer({ onNotify }: ReadinessViewerProps) {
  const [deps, setDeps] = useState<DepsGraph>(SAMPLE_DEPS_GRAPH);
  const [stateEnvelope, setStateEnvelope] = useState<StateEnvelope>(SAMPLE_STATE_ENVELOPE);
  const [depsErrors, setDepsErrors] = useState<ValidationIssue[]>([]);
  const [stateErrors, setStateErrors] = useState<ValidationIssue[]>([]);

  const [ownerFilter, setOwnerFilter] = useState<"all" | DependencyOwner>("all");
  const [phaseFilter, setPhaseFilter] = useState<"all" | DependencyPhase>("all");
  const [driftFilter, setDriftFilter] = useState<"all" | DriftKind>("all");

  const readiness = useMemo(() => calculateReadiness(deps), [deps]);
  const driftSummary = useMemo(() => summarizeDrift(stateEnvelope), [stateEnvelope]);

  const filteredLeaves = useMemo(() => {
    return deps.leaves.filter((leaf) => {
      if (ownerFilter !== "all" && leaf.owner !== ownerFilter) return false;
      if (phaseFilter !== "all" && leaf.phase !== phaseFilter) return false;
      return true;
    });
  }, [deps.leaves, ownerFilter, phaseFilter]);

  const filteredDrift = useMemo(() => {
    if (driftFilter === "all") return stateEnvelope.drift;
    return stateEnvelope.drift.filter((item) => item.kind === driftFilter);
  }, [stateEnvelope.drift, driftFilter]);

  async function handleDepsUpload(file: File | undefined) {
    if (!file) return;
    try {
      const parsed: unknown = JSON.parse(await file.text());
      const result = validateDeps(parsed);
      if (!result.valid) {
        setDepsErrors(result.issues);
        onNotify(`Rejected ${file.name}: schema validation failed.`);
        return;
      }
      setDepsErrors([]);
      setDeps(parsed as DepsGraph);
      onNotify(`Loaded validated deps.json (${file.name}).`);
    } catch {
      setDepsErrors([
        { path: "(root)", message: "File is not valid JSON.", keyword: "parse" },
      ]);
      onNotify(`Failed to parse ${file.name} as JSON.`);
    }
  }

  async function handleStateUpload(file: File | undefined) {
    if (!file) return;
    try {
      const parsed: unknown = JSON.parse(await file.text());
      const result = validateState(parsed);
      if (!result.valid) {
        setStateErrors(result.issues);
        onNotify(`Rejected ${file.name}: schema validation failed.`);
        return;
      }
      setStateErrors([]);
      setStateEnvelope(parsed as StateEnvelope);
      onNotify(`Loaded validated state.json (${file.name}).`);
    } catch {
      setStateErrors([
        { path: "(root)", message: "File is not valid JSON.", keyword: "parse" },
      ]);
      onNotify(`Failed to parse ${file.name} as JSON.`);
    }
  }

  return (
    <div className="space-y-5">
      {/* File loader bar */}
      <section aria-labelledby="loader-heading" className="sh-card p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="bp-kicker">Local artifact inspection</p>
            <h2 id="loader-heading" className="text-lg font-semibold mt-0.5">
              Static readiness and 5-dimension drift viewer
            </h2>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => {
                setDeps(SAMPLE_DEPS_GRAPH);
                setStateEnvelope(SAMPLE_STATE_ENVELOPE);
                setDepsErrors([]);
                setStateErrors([]);
                onNotify("Loaded sample deps.json and state.json fixtures.");
              }}
              className="sh-btn-outline px-3 py-2 text-xs inline-flex items-center gap-1.5"
            >
              <FileJson size={14} strokeWidth={1.5} aria-hidden="true" />
              <span>Load sample artifacts</span>
            </button>

            <label className="sh-btn-outline px-3 py-2 text-xs inline-flex items-center gap-1.5">
              <Upload size={14} strokeWidth={1.5} aria-hidden="true" />
              <span>Upload deps.json</span>
              <input
                type="file"
                accept=".json,application/json"
                className="sr-only"
                onChange={(e) => handleDepsUpload(e.target.files?.[0])}
              />
            </label>

            <label className="sh-btn-outline px-3 py-2 text-xs inline-flex items-center gap-1.5">
              <Upload size={14} strokeWidth={1.5} aria-hidden="true" />
              <span>Upload state.json</span>
              <input
                type="file"
                accept=".json,application/json"
                className="sr-only"
                onChange={(e) => handleStateUpload(e.target.files?.[0])}
              />
            </label>
          </div>
        </div>

        {depsErrors.length > 0 ? (
          <div className="sh-notice sh-notice-rose p-3 space-y-1" role="alert">
            <p className="text-xs font-semibold">deps.json validation errors</p>
            <ul className="text-xs list-disc pl-4 bp-muted">
              {depsErrors.map((err, idx) => (
                <li key={`${err.path}-${idx}`}>
                  <span className="bp-mono">{err.path}</span>: {err.message}
                </li>
              ))}
            </ul>
          </div>
        ) : null}

        {stateErrors.length > 0 ? (
          <div className="sh-notice sh-notice-rose p-3 space-y-1" role="alert">
            <p className="text-xs font-semibold">state.json validation errors</p>
            <ul className="text-xs list-disc pl-4 bp-muted">
              {stateErrors.map((err, idx) => (
                <li key={`${err.path}-${idx}`}>
                  <span className="bp-mono">{err.path}</span>: {err.message}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </section>

      {/* Readiness KPI strip */}
      <section aria-label="Readiness metrics" className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="sh-card p-4 space-y-3">
          <div className="flex items-center justify-between">
            <span className="bp-kicker">Overall readiness</span>
            <span className="text-xl font-semibold bp-mono">{readiness.readinessPercent}%</span>
          </div>
          <div
            className="bp-progress-track"
            role="progressbar"
            aria-label="Prerequisite readiness percentage"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={readiness.readinessPercent}
          >
            <div
              className="bp-progress-fill"
              style={{ width: `${readiness.readinessPercent}%` }}
            />
          </div>
          <p className="text-xs bp-muted bp-mono">
            {readiness.resolvedLeaves} / {readiness.totalLeaves} prerequisites resolved
          </p>
        </div>

        <div className="sh-card p-4 space-y-2">
          <span className="bp-kicker">Blocking items by owner</span>
          <div className="grid grid-cols-2 gap-3 pt-1">
            <div className="sh-subtle p-2.5">
              <p className="text-xs bp-muted">Customer</p>
              <p className="text-lg font-semibold bp-mono">
                {readiness.blockingByOwner.customer}
              </p>
            </div>
            <div className="sh-subtle p-2.5">
              <p className="text-xs bp-muted">1CloudHub</p>
              <p className="text-lg font-semibold bp-mono">
                {readiness.blockingByOwner["1cloudhub"]}
              </p>
            </div>
          </div>
        </div>

        <div className="sh-card p-4 space-y-2">
          <span className="bp-kicker">Blocking items by phase</span>
          <div className="grid grid-cols-2 gap-3 pt-1">
            <div className="sh-subtle p-2.5">
              <p className="text-xs bp-mono bp-muted">pre_generate</p>
              <p className="text-lg font-semibold bp-mono">
                {readiness.blockingByPhase.pre_generate}
              </p>
            </div>
            <div className="sh-subtle p-2.5">
              <p className="text-xs bp-mono bp-muted">pre_deploy</p>
              <p className="text-lg font-semibold bp-mono">
                {readiness.blockingByPhase.pre_deploy}
              </p>
            </div>
          </div>
        </div>
      </section>

      {/* Prerequisite Leaves Table */}
      <section aria-labelledby="leaves-heading" className="sh-card p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="bp-kicker">Dependency graph · {deps.schema}</p>
            <h3 id="leaves-heading" className="text-base font-semibold mt-0.5">
              Prerequisite checklist
            </h3>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="flex items-center gap-1" role="group" aria-label="Filter by owner">
              {(["all", "customer", "1cloudhub"] as const).map((owner) => (
                <button
                  key={owner}
                  type="button"
                  aria-pressed={ownerFilter === owner}
                  onClick={() => setOwnerFilter(owner)}
                  className="sh-chip px-2.5 py-1 text-xs"
                >
                  {owner === "all" ? "All owners" : owner === "customer" ? "Customer" : "1CloudHub"}
                </button>
              ))}
            </div>

            <div className="flex items-center gap-1" role="group" aria-label="Filter by phase">
              {(["all", "pre_generate", "pre_deploy"] as const).map((phase) => (
                <button
                  key={phase}
                  type="button"
                  aria-pressed={phaseFilter === phase}
                  onClick={() => setPhaseFilter(phase)}
                  className="sh-chip px-2.5 py-1 text-xs bp-mono"
                >
                  {phase === "all" ? "All phases" : phase}
                </button>
              ))}
            </div>
          </div>
        </div>

        <div
          className="overflow-x-auto"
          tabIndex={0}
          role="region"
          aria-label="Prerequisite checklist table"
        >
          <table className="bp-table">
            <thead>
              <tr>
                <th>Prerequisite ID</th>
                <th>Phase</th>
                <th>Owner &amp; Role</th>
                <th>Status</th>
                <th>Blocking</th>
                <th>Evidence</th>
              </tr>
            </thead>
            <tbody>
              {filteredLeaves.map((leaf) => {
                const badgeClass =
                  leaf.status === "verified" || leaf.status === "provided"
                    ? "sh-badge-mint"
                    : leaf.status === "waived"
                      ? "sh-badge-sky"
                      : leaf.blocking
                        ? "sh-badge-rose"
                        : "sh-badge-orange";
                return (
                  <tr key={leaf.id}>
                    <td className="bp-mono text-xs font-medium">{leaf.id}</td>
                    <td className="bp-mono text-xs">{leaf.phase}</td>
                    <td>
                      <div className="text-xs font-medium">
                        {leaf.owner === "customer" ? "Customer" : "1CloudHub"}
                      </div>
                      <div className="text-xs bp-muted">{leaf.role}</div>
                    </td>
                    <td>
                      <span className={`sh-badge ${badgeClass} px-2 py-0.5 text-xs bp-mono`}>
                        {leaf.status}
                      </span>
                    </td>
                    <td className="text-xs">
                      {leaf.blocking ? (
                        <span
                          className="inline-flex items-center gap-1 font-medium"
                          style={{ color: "var(--ds-rose-fg)" }}
                        >
                          <AlertTriangle size={13} strokeWidth={1.5} aria-hidden="true" />
                          <span>Yes</span>
                        </span>
                      ) : (
                        <span className="bp-muted">No</span>
                      )}
                    </td>
                    <td className="text-xs bp-muted">
                      {leaf.evidence ?? "Pending evidence"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      {/* 5-Dimension Drift Table */}
      <section aria-labelledby="drift-heading" className="sh-card p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Activity size={18} strokeWidth={1.5} aria-hidden="true" />
            <div>
              <p className="bp-kicker">
                Observed state · {stateEnvelope.schema} · {stateEnvelope.customer} ({stateEnvelope.environment})
              </p>
              <h3 id="drift-heading" className="text-base font-semibold mt-0.5">
                5-dimension drift report
              </h3>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Filter by drift dimension">
            <button
              type="button"
              aria-pressed={driftFilter === "all"}
              onClick={() => setDriftFilter("all")}
              className="sh-chip px-2.5 py-1 text-xs"
            >
              All ({driftSummary.total})
            </button>
            {DRIFT_DIMENSIONS.map((dim) => (
              <button
                key={dim}
                type="button"
                aria-pressed={driftFilter === dim}
                onClick={() => setDriftFilter(dim)}
                className="sh-chip px-2.5 py-1 text-xs bp-mono"
              >
                {dim} ({driftSummary.byDimension[dim]})
              </button>
            ))}
          </div>
        </div>

        <div
          className="overflow-x-auto"
          tabIndex={0}
          role="region"
          aria-label="5-dimension drift report table"
        >
          <table className="bp-table">
            <thead>
              <tr>
                <th>Dimension</th>
                <th>Severity</th>
                <th>Path</th>
                <th>Desired</th>
                <th>Observed</th>
                <th>Owner</th>
                <th>Remediation</th>
              </tr>
            </thead>
            <tbody>
              {filteredDrift.length === 0 ? (
                <tr>
                  <td colSpan={7} className="text-xs bp-muted py-4">
                    <span className="inline-flex items-center gap-1.5">
                      <CheckCircle2 size={14} strokeWidth={1.5} aria-hidden="true" />
                      <span>No drift items in this dimension.</span>
                    </span>
                  </td>
                </tr>
              ) : (
                filteredDrift.map((item, index) => {
                  const sevClass =
                    item.severity === "blocking"
                      ? "sh-badge-rose"
                      : item.severity === "warning"
                        ? "sh-badge-orange"
                        : "sh-badge-sky";
                  return (
                    <tr key={`${item.kind}-${item.path}-${index}`}>
                      <td className="bp-mono text-xs font-medium">{item.kind}</td>
                      <td>
                        <span className={`sh-badge ${sevClass} px-2 py-0.5 text-xs bp-mono`}>
                          {item.severity}
                        </span>
                      </td>
                      <td className="bp-mono text-xs">{item.path}</td>
                      <td className="bp-mono text-xs">{String(item.desired)}</td>
                      <td className="bp-mono text-xs">{String(item.observed)}</td>
                      <td className="text-xs">
                        {item.owner === "customer" ? "Customer" : "1CloudHub"}
                      </td>
                      <td className="text-xs bp-muted">{item.remediation}</td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
