import { useMemo, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ClipboardCopy,
  Download,
  FileCode2,
  Layers,
  ShieldCheck,
} from "lucide-react";
import {
  type BlueprintBundle,
  type DataResidency,
  type GeoAllowedCapability,
  type Profile,
  type RecipeKind,
  type RepoProvider,
  type RepoVisibility,
  type ReviewMode,
  type SapKind,
  type SapWriteMode,
  type Sector,
  type TenancyMode,
  validateBundle,
} from "../lib/contracts";
import { BLUEPRINT_PRESETS, DEFAULT_LANGUAGES } from "../lib/presets";
import { toggleMultiSelectValue } from "../lib/readiness";
import { buildExportBundle, downloadTextFile } from "../lib/yaml";
import { ExtensibleMultiSelect } from "./ExtensibleMultiSelect";

const LANGUAGE_PATTERN = /^[a-z]{2}(-[A-Z]{2})?$/;

const RECIPE_OPTIONS: readonly { value: RecipeKind; label: string }[] = [
  { value: "doc-ai-erp", label: "Document AI to ERP (doc-ai-erp)" },
  { value: "rag-helpdesk", label: "Knowledge base helpdesk (rag-helpdesk)" },
  { value: "data-chat", label: "Structured data assistant (data-chat)" },
  { value: "reconcile", label: "Financial reconciliation (reconcile)" },
  { value: "kyc", label: "KYC document verification (kyc)" },
  { value: "sap-agent", label: "SAP workflow assistant (sap-agent)" },
  { value: "website-chatbot", label: "Website assistant (website-chatbot)" },
];

const GEO_OPTIONS: readonly { value: GeoAllowedCapability; label: string }[] = [
  { value: "judge", label: "Evaluation judge (judge)" },
  { value: "guardrails", label: "Safety guardrails (guardrails)" },
];

interface RequirementsFormProps {
  onNotify: (message: string) => void;
}

export function RequirementsForm({ onNotify }: RequirementsFormProps) {
  const [activePresetId, setActivePresetId] = useState<string>(BLUEPRINT_PRESETS[0].id);
  const [bundle, setBundle] = useState<BlueprintBundle>(() =>
    structuredClone(BLUEPRINT_PRESETS[0].bundle),
  );
  const [includeSap, setIncludeSap] = useState<boolean>(
    Boolean(BLUEPRINT_PRESETS[0].bundle.requirements.integrations?.sap),
  );
  const [includeRepo, setIncludeRepo] = useState<boolean>(
    Boolean(BLUEPRINT_PRESETS[0].bundle.requirements.repo),
  );

  const normalizedBundle = useMemo<BlueprintBundle>(() => {
    const req = structuredClone(bundle.requirements);
    if (!includeSap) {
      delete req.integrations;
    } else if (!req.integrations?.sap) {
      req.integrations = {
        sap: {
          kind: "s4_odata",
          write_mode: "prefill",
        },
      };
    }

    if (!includeRepo) {
      delete req.repo;
    } else if (!req.repo) {
      req.repo = {
        provider: "github",
        url: "https://github.com/customer-org/aiapps-solution",
        owner: "customer-org",
        visibility: "private",
        default_branch: "main",
      };
    }

    return {
      customer: bundle.customer,
      requirements: req,
      policy: bundle.policy,
    };
  }, [bundle, includeSap, includeRepo]);

  const validation = useMemo(() => validateBundle(normalizedBundle), [normalizedBundle]);
  const exportFiles = useMemo(() => buildExportBundle(normalizedBundle), [normalizedBundle]);

  function applyPreset(presetId: string) {
    const preset = BLUEPRINT_PRESETS.find((item) => item.id === presetId);
    if (!preset) return;
    setActivePresetId(preset.id);
    setBundle(structuredClone(preset.bundle));
    setIncludeSap(Boolean(preset.bundle.requirements.integrations?.sap));
    setIncludeRepo(Boolean(preset.bundle.requirements.repo));
    onNotify(`Loaded preset: ${preset.label}`);
  }

  async function copyToClipboard(label: string, content: string) {
    try {
      await navigator.clipboard.writeText(content);
      onNotify(`Copied ${label} to clipboard.`);
    } catch {
      onNotify(`Clipboard unavailable. Use Download for ${label}.`);
    }
  }

  const primaryApp = bundle.requirements.apps[0] ?? {
    id: "primary-app",
    recipe: "doc-ai-erp" as RecipeKind,
    review: "required" as ReviewMode,
  };

  function updatePrimaryApp(patch: Partial<typeof primaryApp>) {
    setBundle((prev) => ({
      ...prev,
      requirements: {
        ...prev.requirements,
        apps: [{ ...primaryApp, ...patch }],
      },
    }));
  }

  return (
    <div className="space-y-5">
      {/* Deterministic Local Presets */}
      <section aria-labelledby="presets-heading" className="sh-card p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <p className="bp-kicker">Deterministic local presets</p>
            <h2 id="presets-heading" className="text-lg font-semibold mt-0.5">
              Start from a validated ASEAN blueprint preset
            </h2>
          </div>
          <span className="sh-badge sh-badge-sky px-2.5 py-1 text-xs bp-mono">
            Offline · Schema-validated
          </span>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {BLUEPRINT_PRESETS.map((preset) => {
            const isSelected = activePresetId === preset.id;
            return (
              <button
                key={preset.id}
                type="button"
                aria-pressed={isSelected}
                onClick={() => applyPreset(preset.id)}
                className="sh-subtle p-4 text-left space-y-2 cursor-pointer"
                style={{
                  borderColor: isSelected ? "var(--ds-primary)" : "var(--ds-hairline)",
                  backgroundColor: isSelected ? "var(--ds-sky-bg)" : "var(--ds-subtle)",
                }}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-semibold">{preset.label}</span>
                </div>
                <p className="text-xs bp-muted">{preset.summary}</p>
                <span className="sh-badge px-2 py-0.5 text-xs inline-block">
                  {preset.badge}
                </span>
              </button>
            );
          })}
        </div>
      </section>

      {/* Main 12-column workbench */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
        {/* Left 7 columns: Authoring form */}
        <div className="lg:col-span-7 space-y-5">
          {/* Customer metadata */}
          <section aria-labelledby="customer-heading" className="sh-card p-5 space-y-4">
            <div>
              <p className="bp-kicker">Step 1 · Customer metadata</p>
              <h2 id="customer-heading" className="text-base font-semibold mt-0.5">
                Account and region details
              </h2>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div className="space-y-1">
                <label htmlFor="customer-id" className="block text-sm font-medium">
                  Customer ID (<span className="bp-mono text-xs">customer_id</span>)
                </label>
                <input
                  id="customer-id"
                  type="text"
                  value={bundle.customer.customer_id}
                  onChange={(e) =>
                    setBundle((prev) => ({
                      ...prev,
                      customer: { ...prev.customer, customer_id: e.target.value },
                    }))
                  }
                  className="sh-input bp-mono"
                />
              </div>

              <div className="space-y-1">
                <label htmlFor="customer-name" className="block text-sm font-medium">
                  Organization name
                </label>
                <input
                  id="customer-name"
                  type="text"
                  value={bundle.customer.name}
                  onChange={(e) =>
                    setBundle((prev) => ({
                      ...prev,
                      customer: { ...prev.customer, name: e.target.value },
                    }))
                  }
                  className="sh-input"
                />
              </div>

              <div className="space-y-1">
                <label htmlFor="aws-account-id" className="block text-sm font-medium">
                  AWS account ID (12 digits)
                </label>
                <input
                  id="aws-account-id"
                  type="text"
                  inputMode="numeric"
                  value={bundle.customer.aws_account_id}
                  onChange={(e) =>
                    setBundle((prev) => ({
                      ...prev,
                      customer: { ...prev.customer, aws_account_id: e.target.value },
                    }))
                  }
                  className="sh-input bp-mono"
                />
              </div>

              <div className="space-y-1">
                <label htmlFor="aws-region" className="block text-sm font-medium">
                  Primary AWS region
                </label>
                <input
                  id="aws-region"
                  type="text"
                  value={bundle.customer.region}
                  onChange={(e) =>
                    setBundle((prev) => ({
                      ...prev,
                      customer: { ...prev.customer, region: e.target.value },
                    }))
                  }
                  className="sh-input bp-mono"
                />
              </div>
            </div>
          </section>

          {/* Policy & Tenancy */}
          <section aria-labelledby="policy-heading" className="sh-card p-5 space-y-4">
            <div>
              <p className="bp-kicker">Step 2 · Residency, tenancy and profile</p>
              <h2 id="policy-heading" className="text-base font-semibold mt-0.5">
                Governance and architecture defaults
              </h2>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div className="space-y-1">
                <label htmlFor="profile-select" className="block text-sm font-medium">
                  Solution profile
                </label>
                <select
                  id="profile-select"
                  value={bundle.requirements.profile ?? "standard"}
                  onChange={(e) =>
                    setBundle((prev) => ({
                      ...prev,
                      requirements: {
                        ...prev.requirements,
                        profile: e.target.value as Profile,
                      },
                    }))
                  }
                  className="sh-input"
                >
                  <option value="standard">Standard</option>
                  <option value="budget">Budget</option>
                  <option value="strict">Strict</option>
                </select>
              </div>

              <div className="space-y-1">
                <label htmlFor="tenancy-select" className="block text-sm font-medium">
                  Tenancy mode
                </label>
                <select
                  id="tenancy-select"
                  value={bundle.requirements.tenancy_mode ?? "pooled"}
                  onChange={(e) =>
                    setBundle((prev) => ({
                      ...prev,
                      requirements: {
                        ...prev.requirements,
                        tenancy_mode: e.target.value as TenancyMode,
                      },
                    }))
                  }
                  className="sh-input"
                >
                  <option value="pooled">Pooled (default)</option>
                  <option value="multi_company">Multi-company</option>
                  <option value="single">Single-tenant</option>
                </select>
              </div>

              <div className="space-y-1">
                <label htmlFor="residency-select" className="block text-sm font-medium">
                  Data residency
                </label>
                <select
                  id="residency-select"
                  value={bundle.policy.data_residency}
                  onChange={(e) =>
                    setBundle((prev) => ({
                      ...prev,
                      policy: {
                        ...prev.policy,
                        data_residency: e.target.value as DataResidency,
                      },
                    }))
                  }
                  className="sh-input"
                >
                  <option value="region_only">Region only (default · ap-southeast-1)</option>
                  <option value="apac">APAC cross-region</option>
                  <option value="global">Global</option>
                </select>
              </div>

              <div className="space-y-1">
                <label htmlFor="sector-select" className="block text-sm font-medium">
                  Industry sector
                </label>
                <select
                  id="sector-select"
                  value={bundle.policy.sector ?? "general"}
                  onChange={(e) => {
                    const sector = e.target.value as Sector;
                    setBundle((prev) => ({
                      ...prev,
                      customer: { ...prev.customer, sector },
                      policy: { ...prev.policy, sector },
                    }));
                  }}
                  className="sh-input"
                >
                  <option value="general">General enterprise</option>
                  <option value="bfsi">BFSI (regulated financial services)</option>
                  <option value="public_sector">Public sector</option>
                </select>
              </div>
            </div>

            <div className="space-y-2 pt-1">
              <p className="text-sm font-medium">
                Geo-routing allowed capabilities (<span className="bp-mono text-xs">geo_allowed</span>)
              </p>
              <div className="flex flex-wrap gap-2" role="group" aria-label="Geo-routing allowed capabilities">
                {GEO_OPTIONS.map((opt) => {
                  const selected = (bundle.policy.geo_allowed ?? []).includes(opt.value);
                  return (
                    <button
                      key={opt.value}
                      type="button"
                      aria-pressed={selected}
                      onClick={() =>
                        setBundle((prev) => ({
                          ...prev,
                          policy: {
                            ...prev.policy,
                            geo_allowed: toggleMultiSelectValue(
                              prev.policy.geo_allowed ?? [],
                              opt.value,
                            ) as GeoAllowedCapability[],
                          },
                        }))
                      }
                      className="sh-chip px-3 py-1.5 text-xs"
                    >
                      {opt.label}
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="pt-1">
              <label className="inline-flex items-center gap-2 text-sm cursor-pointer">
                <input
                  type="checkbox"
                  checked={Boolean(bundle.requirements.hardened)}
                  onChange={(e) =>
                    setBundle((prev) => ({
                      ...prev,
                      requirements: { ...prev.requirements, hardened: e.target.checked },
                    }))
                  }
                />
                <span>Enable hardened security controls (VPC endpoints, strict KMS)</span>
              </label>
            </div>
          </section>

          {/* Languages & Recipe */}
          <section aria-labelledby="workflow-heading" className="sh-card p-5 space-y-5">
            <div>
              <p className="bp-kicker">Step 3 · Workflow and working languages</p>
              <h2 id="workflow-heading" className="text-base font-semibold mt-0.5">
                Recipe selection and ASEAN languages
              </h2>
            </div>

            <ExtensibleMultiSelect
              label="Working languages"
              description="Select all document and user languages. Add any additional ISO 639-1 or regional tag (for example ja, km, zh-SG)."
              options={DEFAULT_LANGUAGES}
              selected={bundle.requirements.languages}
              onChange={(nextLanguages) =>
                setBundle((prev) => ({
                  ...prev,
                  requirements: { ...prev.requirements, languages: nextLanguages },
                }))
              }
              addPlaceholder="+ Add other… (e.g. ja, km, zh-SG)"
              validationPattern={LANGUAGE_PATTERN}
              validationHint="Use a 2-letter code or region tag such as en, th, ja, or zh-SG."
            />

            <div className="grid grid-cols-1 sm:grid-cols-[1.45fr_0.95fr_1.1fr] gap-4 pt-2 border-t" style={{ borderColor: "var(--ds-hairline)" }}>
              <div className="space-y-1">
                <label htmlFor="recipe-select" className="block text-sm font-medium">
                  Application recipe
                </label>
                <select
                  id="recipe-select"
                  value={primaryApp.recipe}
                  onChange={(e) => updatePrimaryApp({ recipe: e.target.value as RecipeKind })}
                  className="sh-input"
                >
                  {RECIPE_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>

              <div className="space-y-1">
                <label htmlFor="app-id" className="block text-sm font-medium">
                  Application ID
                </label>
                <input
                  id="app-id"
                  type="text"
                  value={primaryApp.id ?? ""}
                  onChange={(e) =>
                    updatePrimaryApp({ id: e.target.value.trim() || undefined })
                  }
                  className="sh-input bp-mono"
                />
              </div>

              <div className="space-y-1">
                <label htmlFor="review-select" className="block text-sm font-medium">
                  Human review mode
                </label>
                <select
                  id="review-select"
                  value={primaryApp.review ?? "required"}
                  onChange={(e) => updatePrimaryApp({ review: e.target.value as ReviewMode })}
                  className="sh-input"
                >
                  <option value="required">Required on every item</option>
                  <option value="exceptions_only">Exceptions only</option>
                  <option value="none">None (straight-through)</option>
                </select>
              </div>
            </div>
          </section>

          {/* Optional Integrations: SAP & Repository */}
          <section aria-labelledby="integrations-heading" className="sh-card p-5 space-y-5">
            <div>
              <p className="bp-kicker">Step 4 · Optional integrations and repository</p>
              <h2 id="integrations-heading" className="text-base font-semibold mt-0.5">
                ERP destination and handover repository
              </h2>
            </div>

            {/* SAP toggle */}
            <div className="sh-subtle p-4 space-y-3">
              <label className="inline-flex items-center gap-2 text-sm font-medium cursor-pointer">
                <input
                  type="checkbox"
                  checked={includeSap}
                  onChange={(e) => setIncludeSap(e.target.checked)}
                />
                <span>Include SAP ERP integration</span>
              </label>

              {includeSap ? (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 pt-1">
                  <div className="space-y-1">
                    <label htmlFor="sap-kind" className="block text-sm font-medium">
                      SAP connector kind
                    </label>
                    <select
                      id="sap-kind"
                      value={bundle.requirements.integrations?.sap?.kind ?? "s4_odata"}
                      onChange={(e) =>
                        setBundle((prev) => ({
                          ...prev,
                          requirements: {
                            ...prev.requirements,
                            integrations: {
                              sap: {
                                kind: e.target.value as SapKind,
                                write_mode:
                                  prev.requirements.integrations?.sap?.write_mode ?? "prefill",
                                base_url_secret:
                                  prev.requirements.integrations?.sap?.base_url_secret,
                              },
                            },
                          },
                        }))
                      }
                      className="sh-input"
                    >
                      <option value="ecc_btp_proxy">SAP ECC via BTP proxy (ecc_btp_proxy)</option>
                      <option value="s4_odata">SAP S/4HANA OData (s4_odata)</option>
                      <option value="b1">SAP Business One (b1)</option>
                    </select>
                  </div>

                  <div className="space-y-1">
                    <label htmlFor="sap-write-mode" className="block text-sm font-medium">
                      SAP write mode
                    </label>
                    <select
                      id="sap-write-mode"
                      value={bundle.requirements.integrations?.sap?.write_mode ?? "prefill"}
                      onChange={(e) =>
                        setBundle((prev) => ({
                          ...prev,
                          requirements: {
                            ...prev.requirements,
                            integrations: {
                              sap: {
                                kind: prev.requirements.integrations?.sap?.kind ?? "s4_odata",
                                write_mode: e.target.value as SapWriteMode,
                                base_url_secret:
                                  prev.requirements.integrations?.sap?.base_url_secret,
                              },
                            },
                          },
                        }))
                      }
                      className="sh-input"
                    >
                      <option value="prefill">Prefill draft (recommended)</option>
                      <option value="post">Post approved record</option>
                    </select>
                  </div>
                </div>
              ) : null}
            </div>

            {/* Repo toggle */}
            <div className="sh-subtle p-4 space-y-3">
              <label className="inline-flex items-center gap-2 text-sm font-medium cursor-pointer">
                <input
                  type="checkbox"
                  checked={includeRepo}
                  onChange={(e) => setIncludeRepo(e.target.checked)}
                />
                <span>Include customer Git repository details</span>
              </label>

              {includeRepo ? (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 pt-1">
                  <div className="space-y-1">
                    <label htmlFor="repo-provider" className="block text-sm font-medium">
                      Git provider
                    </label>
                    <select
                      id="repo-provider"
                      value={normalizedBundle.requirements.repo?.provider ?? "github"}
                      onChange={(e) =>
                        setBundle((prev) => ({
                          ...prev,
                          requirements: {
                            ...prev.requirements,
                            repo: {
                              ...(normalizedBundle.requirements.repo ?? {
                                provider: "github",
                                url: "https://github.com/customer-org/aiapps-solution",
                                owner: "customer-org",
                                visibility: "private",
                                default_branch: "main",
                              }),
                              provider: e.target.value as RepoProvider,
                            },
                          },
                        }))
                      }
                      className="sh-input"
                    >
                      <option value="github">GitHub</option>
                      <option value="gitlab">GitLab</option>
                      <option value="bitbucket">Bitbucket</option>
                      <option value="codecommit">AWS CodeCommit</option>
                      <option value="azure_devops">Azure DevOps</option>
                    </select>
                  </div>

                  <div className="space-y-1">
                    <label htmlFor="repo-visibility" className="block text-sm font-medium">
                      Repository visibility
                    </label>
                    <select
                      id="repo-visibility"
                      value={normalizedBundle.requirements.repo?.visibility ?? "private"}
                      onChange={(e) =>
                        setBundle((prev) => ({
                          ...prev,
                          requirements: {
                            ...prev.requirements,
                            repo: {
                              ...(normalizedBundle.requirements.repo ?? {
                                provider: "github",
                                url: "https://github.com/customer-org/aiapps-solution",
                                owner: "customer-org",
                                visibility: "private",
                                default_branch: "main",
                              }),
                              visibility: e.target.value as RepoVisibility,
                            },
                          },
                        }))
                      }
                      className="sh-input"
                    >
                      <option value="private">Private</option>
                      <option value="public">Public</option>
                    </select>
                  </div>

                  <div className="space-y-1 sm:col-span-2">
                    <label htmlFor="repo-url" className="block text-sm font-medium">
                      Repository URL
                    </label>
                    <input
                      id="repo-url"
                      type="url"
                      value={normalizedBundle.requirements.repo?.url ?? ""}
                      onChange={(e) =>
                        setBundle((prev) => ({
                          ...prev,
                          requirements: {
                            ...prev.requirements,
                            repo: {
                              ...(normalizedBundle.requirements.repo ?? {
                                provider: "github",
                                url: "",
                                owner: "customer-org",
                                visibility: "private",
                                default_branch: "main",
                              }),
                              url: e.target.value,
                            },
                          },
                        }))
                      }
                      className="sh-input bp-mono"
                    />
                  </div>

                  <div className="space-y-1">
                    <label htmlFor="repo-owner" className="block text-sm font-medium">
                      Repository owner
                    </label>
                    <input
                      id="repo-owner"
                      type="text"
                      value={normalizedBundle.requirements.repo?.owner ?? ""}
                      onChange={(e) =>
                        setBundle((prev) => ({
                          ...prev,
                          requirements: {
                            ...prev.requirements,
                            repo: {
                              ...(normalizedBundle.requirements.repo ?? {
                                provider: "github",
                                url: "https://github.com/customer-org/aiapps-solution",
                                owner: "",
                                visibility: "private",
                                default_branch: "main",
                              }),
                              owner: e.target.value,
                            },
                          },
                        }))
                      }
                      className="sh-input bp-mono"
                    />
                  </div>

                  <div className="space-y-1">
                    <label htmlFor="repo-branch" className="block text-sm font-medium">
                      Default branch
                    </label>
                    <input
                      id="repo-branch"
                      type="text"
                      value={normalizedBundle.requirements.repo?.default_branch ?? "main"}
                      onChange={(e) =>
                        setBundle((prev) => ({
                          ...prev,
                          requirements: {
                            ...prev.requirements,
                            repo: {
                              ...(normalizedBundle.requirements.repo ?? {
                                provider: "github",
                                url: "https://github.com/customer-org/aiapps-solution",
                                owner: "customer-org",
                                visibility: "private",
                                default_branch: "main",
                              }),
                              default_branch: e.target.value,
                            },
                          },
                        }))
                      }
                      className="sh-input bp-mono"
                    />
                  </div>
                </div>
              ) : null}
            </div>
          </section>
        </div>

        {/* Right 5 columns: Live contract validation & export */}
        <aside className="lg:col-span-5 space-y-5">
          <section
            aria-labelledby="validation-heading"
            aria-live="polite"
            className="sh-card p-5 space-y-4"
          >
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <ShieldCheck size={18} strokeWidth={1.5} aria-hidden="true" />
                <h2 id="validation-heading" className="text-base font-semibold">
                  Live contract validation
                </h2>
              </div>
              <span
                className={`sh-badge px-2.5 py-1 text-xs bp-mono ${
                  validation.valid ? "sh-badge-mint" : "sh-badge-rose"
                }`}
              >
                {validation.valid
                  ? "Valid · 0 errors"
                  : `${validation.totalIssues} schema issue${validation.totalIssues === 1 ? "" : "s"}`}
              </span>
            </div>

            <div className="space-y-2.5">
              {(
                [
                  { name: "customer.json", result: validation.customer },
                  { name: "requirements.yaml", result: validation.requirements },
                  { name: "policy.yaml", result: validation.policy },
                ] as const
              ).map(({ name, result }) => (
                <div
                  key={name}
                  className={`sh-notice p-3 space-y-1 ${
                    result.valid ? "sh-notice-mint" : "sh-notice-rose"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold bp-mono">{name}</span>
                    {result.valid ? (
                      <span
                        className="text-xs inline-flex items-center gap-1"
                        style={{ color: "var(--ds-mint-fg)" }}
                      >
                        <CheckCircle2 size={14} strokeWidth={1.5} aria-hidden="true" />
                        <span>Passed</span>
                      </span>
                    ) : (
                      <span
                        className="text-xs inline-flex items-center gap-1"
                        style={{ color: "var(--ds-rose-fg)" }}
                      >
                        <AlertTriangle size={14} strokeWidth={1.5} aria-hidden="true" />
                        <span>{result.issues.length} failed</span>
                      </span>
                    )}
                  </div>
                  {!result.valid ? (
                    <ul className="text-xs space-y-1 pl-4 list-disc bp-muted">
                      {result.issues.map((issue, idx) => (
                        <li key={`${issue.path}-${idx}`}>
                          <span className="bp-mono">{issue.path}</span>: {issue.message}
                        </li>
                      ))}
                    </ul>
                  ) : null}
                </div>
              ))}
            </div>
          </section>

          <section aria-labelledby="export-heading" className="sh-card p-5 space-y-4">
            <div className="flex items-center gap-2">
              <Layers size={18} strokeWidth={1.5} aria-hidden="true" />
              <h2 id="export-heading" className="text-base font-semibold">
                Export Stage 1 configuration pack
              </h2>
            </div>

            <p className="text-xs bp-muted">
              Download or copy deterministic files validated directly against the canonical
              v1 contracts. Zero data leaves your browser.
            </p>

            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={!validation.valid}
                onClick={() => {
                  downloadTextFile("blueprint-bundle.json", exportFiles.combinedJson, "application/json");
                  onNotify("Downloaded blueprint-bundle.json.");
                }}
                className="sh-btn-primary px-4 py-2 text-sm inline-flex items-center gap-2 disabled:opacity-50"
              >
                <Download size={16} strokeWidth={1.5} aria-hidden="true" />
                <span>Download full bundle</span>
              </button>
            </div>

            <div className="space-y-2 pt-2 border-t" style={{ borderColor: "var(--ds-hairline)" }}>
              {(
                [
                  {
                    filename: "requirements.yaml",
                    content: exportFiles.requirementsYaml,
                    mime: "application/yaml",
                  },
                  {
                    filename: "policy.yaml",
                    content: exportFiles.policyYaml,
                    mime: "application/yaml",
                  },
                  {
                    filename: "customer.json",
                    content: exportFiles.customerJson,
                    mime: "application/json",
                  },
                ] as const
              ).map((file) => (
                <div
                  key={file.filename}
                  className="sh-subtle px-3 py-2 flex items-center justify-between gap-2"
                >
                  <span className="text-xs bp-mono font-medium">{file.filename}</span>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => copyToClipboard(file.filename, file.content)}
                      className="sh-btn-outline px-2.5 py-1 text-xs inline-flex items-center gap-1"
                    >
                      <ClipboardCopy size={13} strokeWidth={1.5} aria-hidden="true" />
                      <span>Copy</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        downloadTextFile(file.filename, file.content, file.mime);
                        onNotify(`Downloaded ${file.filename}.`);
                      }}
                      className="sh-btn-outline px-2.5 py-1 text-xs inline-flex items-center gap-1"
                    >
                      <Download size={13} strokeWidth={1.5} aria-hidden="true" />
                      <span>Download</span>
                    </button>
                  </div>
                </div>
              ))}
            </div>

            {/* Tier 3 technical disclosure (collapsed by default) */}
            <details className="sh-subtle p-3">
              <summary className="text-xs font-medium cursor-pointer inline-flex items-center gap-1.5">
                <FileCode2 size={14} strokeWidth={1.5} aria-hidden="true" />
                <span>Inspect generated files (1CloudHub technical preview)</span>
              </summary>
              <div className="mt-3 space-y-3">
                <div>
                  <p className="bp-kicker mb-1">requirements.yaml</p>
                  <pre className="bp-surface p-2.5 text-xs bp-mono overflow-x-auto border" style={{ borderColor: "var(--ds-hairline)" }}>
                    {exportFiles.requirementsYaml}
                  </pre>
                </div>
                <div>
                  <p className="bp-kicker mb-1">policy.yaml</p>
                  <pre className="bp-surface p-2.5 text-xs bp-mono overflow-x-auto border" style={{ borderColor: "var(--ds-hairline)" }}>
                    {exportFiles.policyYaml}
                  </pre>
                </div>
                <div>
                  <p className="bp-kicker mb-1">customer.json</p>
                  <pre className="bp-surface p-2.5 text-xs bp-mono overflow-x-auto border" style={{ borderColor: "var(--ds-hairline)" }}>
                    {exportFiles.customerJson}
                  </pre>
                </div>
              </div>
            </details>
          </section>
        </aside>
      </div>
    </div>
  );
}
