import { useEffect, useId, useMemo, useState } from "react";
import {
  CheckCircle2,
  Copy,
  Download,
  GitPullRequest,
  Moon,
  Plus,
  RotateCcw,
  ShieldAlert,
  Sun,
  X,
} from "lucide-react";
import {
  APPROVED_SINGAPORE_MODELS,
  DEFAULT_GUARDRAIL_PRESETS,
  DRAFT_ONLY_POLICY,
  GOLDEN_EVAL_CASES,
  PROD_BASELINE_CONFIG,
  assertDraftOnlyAction,
  buildCalibrationPrBundle,
  evaluateCalibrationDraft,
  type CalibrationConfig,
} from "./lib/calibration";

function formatPct(rate: number): string {
  return `${Math.round(rate * 1000) / 10}%`;
}

export function App() {
  const [theme, setTheme] = useState<"light" | "dark">("light");
  const [draft, setDraft] = useState<CalibrationConfig>(() => ({
    ...PROD_BASELINE_CONFIG,
    guardrails: [...PROD_BASELINE_CONFIG.guardrails],
    matchRules: PROD_BASELINE_CONFIG.matchRules.map((rule) => ({ ...rule })),
  }));
  const [customGuardrail, setCustomGuardrail] = useState("");
  const [exportModalOpen, setExportModalOpen] = useState(false);
  const [copiedPatch, setCopiedPatch] = useState(false);

  const promptId = useId();
  const thresholdId = useId();
  const modelId = useId();
  const customGuardrailId = useId();
  const modalTitleId = useId();

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
  }, [theme]);

  useEffect(() => {
    if (!exportModalOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        setExportModalOpen(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [exportModalOpen]);

  const evalSummary = useMemo(
    () =>
      evaluateCalibrationDraft(PROD_BASELINE_CONFIG, draft, GOLDEN_EVAL_CASES),
    [draft],
  );

  const prBundle = useMemo(
    () => buildCalibrationPrBundle(PROD_BASELINE_CONFIG, draft, evalSummary),
    [draft, evalSummary],
  );

  const allGuardrailOptions = useMemo(() => {
    const set = new Set<string>([
      ...DEFAULT_GUARDRAIL_PRESETS,
      ...draft.guardrails,
    ]);
    return Array.from(set);
  }, [draft.guardrails]);

  const toggleGuardrail = (item: string) => {
    assertDraftOnlyAction("edit_draft");
    setDraft((prev) => {
      const exists = prev.guardrails.includes(item);
      return {
        ...prev,
        guardrails: exists
          ? prev.guardrails.filter((g) => g !== item)
          : [...prev.guardrails, item],
      };
    });
  };

  const addCustomGuardrail = () => {
    assertDraftOnlyAction("edit_draft");
    const trimmed = customGuardrail.trim();
    if (!trimmed) return;
    setDraft((prev) => ({
      ...prev,
      guardrails: prev.guardrails.includes(trimmed)
        ? prev.guardrails
        : [...prev.guardrails, trimmed],
    }));
    setCustomGuardrail("");
  };

  const resetToProdBaseline = () => {
    assertDraftOnlyAction("edit_draft");
    setDraft({
      ...PROD_BASELINE_CONFIG,
      guardrails: [...PROD_BASELINE_CONFIG.guardrails],
      matchRules: PROD_BASELINE_CONFIG.matchRules.map((rule) => ({ ...rule })),
    });
  };

  const handleCopyPatch = async () => {
    try {
      await navigator.clipboard.writeText(prBundle.unifiedDiff);
      setCopiedPatch(true);
      setTimeout(() => setCopiedPatch(false), 2500);
    } catch {
      setCopiedPatch(false);
    }
  };

  const handleDownloadBundle = () => {
    const blob = new Blob([JSON.stringify(prBundle, null, 2)], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `onech-studio-pr-${prBundle.contentDigest.slice(0, 8)}.json`;
    link.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="min-h-screen flex flex-col">
      <header
        className="st-surface border-b px-5 py-3"
        style={{ borderColor: "var(--ds-hairline)" }}
      >
        <div className="max-w-7xl mx-auto flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div>
              <div className="st-kicker">ONECH BY 1CLOUDHUB</div>
              <h1 className="text-base font-semibold m-0">
                onech Studio · Calibration playground
              </h1>
            </div>
            <span className="sh-badge sh-badge-orange px-2.5 py-1 text-xs font-medium">
              Draft only · PR required
            </span>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              className="sh-btn-outline inline-flex items-center gap-1.5 px-3 py-1.5 text-sm"
              onClick={resetToProdBaseline}
            >
              <RotateCcw size={15} strokeWidth={1.5} aria-hidden="true" />
              <span>Reset to baseline</span>
            </button>
            <button
              type="button"
              className="sh-btn-outline inline-flex items-center gap-1.5 px-3 py-1.5 text-sm"
              aria-label={
                theme === "light"
                  ? "Switch to dark theme"
                  : "Switch to light theme"
              }
              onClick={() =>
                setTheme((prev) => (prev === "light" ? "dark" : "light"))
              }
            >
              {theme === "light" ? (
                <Moon size={15} strokeWidth={1.5} aria-hidden="true" />
              ) : (
                <Sun size={15} strokeWidth={1.5} aria-hidden="true" />
              )}
              <span>{theme === "light" ? "Dark" : "Light"}</span>
            </button>
            <button
              type="button"
              className="sh-btn-primary inline-flex items-center gap-1.5 px-4 py-1.5 text-sm"
              onClick={() => {
                assertDraftOnlyAction("export_git_pr");
                setExportModalOpen(true);
              }}
            >
              <GitPullRequest size={15} strokeWidth={1.5} aria-hidden="true" />
              <span>Export draft as Git PR</span>
            </button>
          </div>
        </div>
      </header>

      <main className="max-w-7xl w-full mx-auto px-5 py-5 flex-1 flex flex-col gap-5">
        <div
          className="sh-notice sh-notice-orange px-4 py-3 flex flex-wrap items-center justify-between gap-3"
          role="status"
        >
          <div className="flex items-start gap-2.5">
            <ShieldAlert
              size={18}
              strokeWidth={1.5}
              className="shrink-0 mt-0.5"
              aria-hidden="true"
            />
            <div className="text-sm">
              <strong>Draft-only calibration workspace.</strong> Changes never
              publish directly to production. Export a deterministic Git PR
              patch and validate it with{" "}
              <code className="st-mono">
                {DRAFT_ONLY_POLICY.requiredGateCommand}
              </code>
              .
            </div>
          </div>
          <span className="st-mono text-xs st-faint">
            Region: {draft.region}
          </span>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
          {/* Left 5/12: Draft controls */}
          <section
            className="lg:col-span-5 flex flex-col gap-4"
            aria-label="Draft calibration controls"
          >
            <div className="sh-card p-4 flex flex-col gap-4">
              <div>
                <div className="st-kicker">PROMPT & MODEL</div>
                <h2 className="text-sm font-semibold mt-0.5 mb-0">
                  Draft extraction instructions
                </h2>
              </div>

              <div className="flex flex-col gap-1.5">
                <label htmlFor={promptId} className="text-sm font-medium">
                  System prompt (<code className="st-mono">prompt.md</code>)
                </label>
                <textarea
                  id={promptId}
                  rows={7}
                  className="sh-input st-mono text-xs"
                  value={draft.promptMarkdown}
                  onChange={(event) => {
                    assertDraftOnlyAction("edit_draft");
                    setDraft((prev) => ({
                      ...prev,
                      promptMarkdown: event.target.value,
                    }));
                  }}
                />
              </div>

              <div className="flex flex-col gap-1.5">
                <label htmlFor={modelId} className="text-sm font-medium">
                  Amazon Bedrock model (Singapore)
                </label>
                <select
                  id={modelId}
                  className="sh-input"
                  value={draft.bedrockModelId}
                  onChange={(event) => {
                    assertDraftOnlyAction("edit_draft");
                    setDraft((prev) => ({
                      ...prev,
                      bedrockModelId: event.target.value,
                    }));
                  }}
                >
                  {APPROVED_SINGAPORE_MODELS.map((model) => (
                    <option key={model.id} value={model.id}>
                      {model.label}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="sh-card p-4 flex flex-col gap-4">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <div className="st-kicker">THRESHOLD & MATCH RULES</div>
                  <h2 className="text-sm font-semibold mt-0.5 mb-0">
                    Auto-post confidence gate
                  </h2>
                </div>
                <span className="sh-badge sh-badge-sky px-2.5 py-0.5 st-mono text-xs font-semibold">
                  {draft.autoPostThreshold.toFixed(2)}
                </span>
              </div>

              <div className="flex flex-col gap-1.5">
                <label htmlFor={thresholdId} className="text-sm font-medium">
                  Minimum auto-post confidence (baseline{" "}
                  <span className="st-mono">
                    {PROD_BASELINE_CONFIG.autoPostThreshold.toFixed(2)}
                  </span>
                  )
                </label>
                <input
                  id={thresholdId}
                  type="range"
                  min={0.7}
                  max={0.99}
                  step={0.01}
                  value={draft.autoPostThreshold}
                  onChange={(event) => {
                    assertDraftOnlyAction("edit_draft");
                    setDraft((prev) => ({
                      ...prev,
                      autoPostThreshold: Number(event.target.value),
                    }));
                  }}
                />
                <div className="flex justify-between text-xs st-faint st-mono">
                  <span>0.70</span>
                  <span>0.85</span>
                  <span>0.99</span>
                </div>
              </div>

              <div className="flex flex-col gap-3">
                {draft.matchRules.map((rule) => (
                  <div
                    key={rule.id}
                    className="sh-subtle p-3 flex flex-col gap-2"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <label className="text-sm font-medium flex items-center gap-2 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={rule.enabled}
                          onChange={(event) => {
                            assertDraftOnlyAction("edit_draft");
                            setDraft((prev) => ({
                              ...prev,
                              matchRules: prev.matchRules.map((item) =>
                                item.id === rule.id
                                  ? { ...item, enabled: event.target.checked }
                                  : item,
                              ),
                            }));
                          }}
                        />
                        <span>{rule.label}</span>
                      </label>
                      <span className="st-mono text-xs st-faint">{rule.id}</span>
                    </div>

                    {rule.id === "total_equals_sum_of_lines" && (
                      <div className="flex items-center gap-2 text-xs">
                        <label
                          htmlFor={`tol-${rule.id}`}
                          className="st-muted shrink-0"
                        >
                          Tolerance (SGD):
                        </label>
                        <input
                          id={`tol-${rule.id}`}
                          type="number"
                          min={0}
                          max={100}
                          step={0.01}
                          className="sh-input st-mono"
                          style={{ maxWidth: "120px" }}
                          value={rule.toleranceAmount}
                          onChange={(event) => {
                            assertDraftOnlyAction("edit_draft");
                            const parsed = Number(event.target.value);
                            setDraft((prev) => ({
                              ...prev,
                              matchRules: prev.matchRules.map((item) =>
                                item.id === rule.id
                                  ? {
                                      ...item,
                                      toleranceAmount: Number.isNaN(parsed)
                                        ? 0
                                        : parsed,
                                    }
                                  : item,
                              ),
                            }));
                          }}
                        />
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>

            <div className="sh-card p-4 flex flex-col gap-3">
              <div>
                <div className="st-kicker">GUARDRAILS (EXTENSIBLE)</div>
                <h2 className="text-sm font-semibold mt-0.5 mb-0">
                  Active policy guardrails
                </h2>
              </div>

              <div className="flex flex-wrap gap-2">
                {allGuardrailOptions.map((item) => {
                  const pressed = draft.guardrails.includes(item);
                  return (
                    <button
                      key={item}
                      type="button"
                      className="sh-chip px-2.5 py-1 text-xs"
                      aria-pressed={pressed}
                      onClick={() => toggleGuardrail(item)}
                    >
                      {item}
                    </button>
                  );
                })}
              </div>

              <div className="flex gap-2">
                <label htmlFor={customGuardrailId} className="sr-only">
                  Add custom guardrail
                </label>
                <input
                  id={customGuardrailId}
                  type="text"
                  className="sh-input text-xs"
                  placeholder="+ Add other guardrail…"
                  value={customGuardrail}
                  onChange={(event) => setCustomGuardrail(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") {
                      event.preventDefault();
                      addCustomGuardrail();
                    }
                  }}
                />
                <button
                  type="button"
                  className="sh-btn-outline inline-flex items-center gap-1 px-3 py-1.5 text-xs shrink-0"
                  onClick={addCustomGuardrail}
                >
                  <Plus size={14} strokeWidth={1.5} aria-hidden="true" />
                  <span>Add</span>
                </button>
              </div>
            </div>
          </section>

          {/* Right 7/12: Golden eval comparison */}
          <section
            className="lg:col-span-7 flex flex-col gap-4"
            aria-label="Golden evaluation comparison"
          >
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <div className="sh-card p-3">
                <div className="st-kicker">DRAFT ACCURACY</div>
                <div className="text-xl font-semibold st-mono mt-1">
                  {formatPct(evalSummary.draftAccuracy)}
                </div>
                <div className="text-xs st-muted mt-0.5">
                  Prod: {formatPct(evalSummary.prodAccuracy)}
                </div>
              </div>
              <div className="sh-card p-3">
                <div className="st-kicker">ACCURACY DELTA</div>
                <div className="text-xl font-semibold st-mono mt-1">
                  {evalSummary.accuracyDelta >= 0 ? "+" : ""}
                  {formatPct(evalSummary.accuracyDelta)}
                </div>
                <div className="text-xs st-muted mt-0.5">
                  {evalSummary.improvements} improved
                </div>
              </div>
              <div className="sh-card p-3">
                <div className="st-kicker">AUTO-POST RATE</div>
                <div className="text-xl font-semibold st-mono mt-1">
                  {formatPct(evalSummary.draftAutoPostRate)}
                </div>
                <div className="text-xs st-muted mt-0.5">
                  HITL: {evalSummary.draftHitlCount} / {evalSummary.totalCases}
                </div>
              </div>
              <div className="sh-card p-3">
                <div className="st-kicker">REGRESSIONS</div>
                <div className="text-xl font-semibold st-mono mt-1">
                  {evalSummary.regressions}
                </div>
                <div className="text-xs st-muted mt-0.5">
                  {evalSummary.regressions === 0
                    ? "Ready for PR export"
                    : "Review before PR"}
                </div>
              </div>
            </div>

            {evalSummary.regressions > 0 ? (
              <div
                className="sh-notice sh-notice-rose px-4 py-3 text-sm"
                role="alert"
              >
                <strong>
                  {evalSummary.regressions} regression(s) detected against
                  production baseline.
                </strong>{" "}
                Tighten the auto-post threshold or re-enable match rules before
                opening a PR.
              </div>
            ) : (
              <div
                className="sh-notice sh-notice-mint px-4 py-3 text-sm flex items-center gap-2"
                role="status"
              >
                <CheckCircle2 size={16} strokeWidth={1.5} aria-hidden="true" />
                <span>
                  Zero regressions across {evalSummary.totalCases} local golden
                  evaluation cases.
                </span>
              </div>
            )}

            <div className="sh-card overflow-hidden">
              <div
                className="px-4 py-3 border-b flex items-center justify-between"
                style={{ borderColor: "var(--ds-hairline)" }}
              >
                <div>
                  <div className="st-kicker">LOCAL GOLDEN EVAL SUITE</div>
                  <h2 className="text-sm font-semibold mt-0.5 mb-0">
                    Draft vs. production baseline
                  </h2>
                </div>
                <span className="st-mono text-xs st-faint">
                  Digest: {prBundle.contentDigest.slice(0, 8)}
                </span>
              </div>

              <div className="overflow-x-auto">
                <table className="st-table">
                  <thead>
                    <tr>
                      <th>CASE</th>
                      <th>SCENARIO</th>
                      <th style={{ textAlign: "right" }}>CONF.</th>
                      <th>PROD</th>
                      <th>DRAFT</th>
                      <th>STATUS</th>
                    </tr>
                  </thead>
                  <tbody>
                    {evalSummary.cases.map((row) => (
                      <tr key={row.caseId}>
                        <td className="st-mono font-medium whitespace-nowrap">{row.caseId}</td>
                        <td>{row.scenario}</td>
                        <td
                          className="st-mono"
                          style={{ textAlign: "right" }}
                        >
                          {row.confidence.toFixed(2)}
                        </td>
                        <td className="st-mono text-xs">{row.prodDecision}</td>
                        <td className="st-mono text-xs">{row.draftDecision}</td>
                        <td>
                          <span
                            className={`sh-badge px-2 py-0.5 text-xs ${
                              row.change === "improved"
                                ? "sh-badge-mint"
                                : row.change === "regressed"
                                  ? "sh-badge-rose"
                                  : "sh-badge-sky"
                            }`}
                          >
                            {row.change}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </section>
        </div>
      </main>

      {exportModalOpen && (
        <div
          className="st-scrim"
          role="presentation"
          onClick={() => setExportModalOpen(false)}
        >
          <div
            className="sh-card max-w-2xl w-full p-5 flex flex-col gap-4"
            role="dialog"
            aria-modal="true"
            aria-labelledby={modalTitleId}
            onClick={(event) => event.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <div className="st-kicker">DRAFT-ONLY GIT PR EXPORT</div>
                <h2 id={modalTitleId} className="text-base font-semibold mt-0.5 mb-0">
                  Export calibration draft as pull request bundle
                </h2>
              </div>
              <button
                type="button"
                className="sh-btn-outline p-1.5"
                aria-label="Close export modal"
                onClick={() => setExportModalOpen(false)}
              >
                <X size={16} strokeWidth={1.5} aria-hidden="true" />
              </button>
            </div>

            <div className="sh-subtle p-3 text-xs flex flex-col gap-1 st-mono">
              <div>Branch: {prBundle.branchName}</div>
              <div>Gate: {prBundle.gateCommand}</div>
              <div>Digest: {prBundle.contentDigest}</div>
            </div>

            <pre
              className="sh-subtle p-3 text-xs st-mono overflow-x-auto max-h-64 m-0"
              aria-label="Unified diff preview"
            >
              {prBundle.unifiedDiff}
            </pre>

            <div className="flex flex-wrap items-center justify-end gap-2">
              <button
                type="button"
                className="sh-btn-outline inline-flex items-center gap-1.5 px-3 py-1.5 text-sm"
                onClick={handleCopyPatch}
              >
                <Copy size={15} strokeWidth={1.5} aria-hidden="true" />
                <span>{copiedPatch ? "Copied patch" : "Copy diff patch"}</span>
              </button>
              <button
                type="button"
                className="sh-btn-primary inline-flex items-center gap-1.5 px-4 py-1.5 text-sm"
                onClick={handleDownloadBundle}
              >
                <Download size={15} strokeWidth={1.5} aria-hidden="true" />
                <span>Download PR bundle</span>
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
