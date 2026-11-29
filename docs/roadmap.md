# Roadmap

onech-aiapps is built in three phases. Parts with proven reuse ship first, and each later part waits for evidence from real deals. The full design is in [spec.md](spec.md); the build plan there is the source of truth, and this page summarises it.

```mermaid
flowchart LR
  P1["Phase 1 · Lean core<br/>Agent-parallel Tracks A/B/C<br/>doc-ai-erp + pooled ControlPlane<br/>on IDP Accelerator + static Blueprint"] -->|Phase 1 review passes| P2["Phase 2 · Widen<br/>agents (FAST), chat and data recipes,<br/>multi_company tenancy"]
  P2 -->|per item: 3 customer groups| P3["Phase 3 · Platform<br/>jsii/TS, UI packages, ontology,<br/>BYOA data plane, hardened overlay"]
  P1 -.->|review fails| K["Shrink to a template repo"]
```

## Why phased

A 22 Nov 2026 review found 17 features rebuilt 95 times across 15 repos, and found that AWS's own templates (IDP Accelerator, FAST, GenU, AgentCore) already cover about 55–65% of the spec. So Phase 1 is narrow: build what AWS does not ship (SAP connectors, the SEA PII pack, template Excel, the residency and region gate, bounded pipeline envelopes, and the pooled `ControlPlane` with `FORCE RLS`) and assemble the IDP Accelerator for the rest (FAST moves to Phase 2 with AgentCore). BYOA cross-account data planes, ontology, jsii/TypeScript, the hardened overlay and the feedback loop wait until real deals prove the need.

| Phase | Scope | Gate to start | Done when |
| --- | --- | --- | --- |
| 1 Lean core (agent-parallel Tracks A/B/C, ~4–5 weeks) | **Track A (Thin Python runtime `onech-aiapps` with capability extras `[db]`, `[docai]`, `[excel]`, `[sap]`, `[pii]`):** `db` (RDS PG 18.3-R2 + Alembic + `FORCE RLS` + `tenant_scope`), `tenancy`, `api`, `auth` (Cognito by default), `storage` (anti-recursion guards), audit, records list and export, `llm` with budgets/per-run caps/token tracking, `docai` (textract \| vision\_llm), `hitl`, `jobs` (bounded `StepEnvelope` DAG + circuit breakers), `sap`, `evals` gate, split SEA PII (`deterministic` log scrubber + async `LLM` recogniser), template Excel, residency/region gate, and scope refusal gate (exit `10` for cyclic/ill-defined workflows). **Track B (Separate CLI `onech-aiapps-cli`, CDK & Recipe):** `discover`, `compose` (`deps.json` with `pre_generate\|pre_deploy`, `onech.state/1`, 14-case L1 matrix), `pricing sync`, `preflight`, `validate`, `generate`, `eject`, `gate` (`--mode pr` \| `--mode deploy`), `doctor`, `deploy`, optional local `ui` bridge; jsii-safe Python CDK (`Solution` + default pooled `ControlPlane`) over IDP Accelerator (BDA off); `doc-ai-erp` recipe. **Track C (Frontend):** Static zero-TPRM `onech Blueprint` (`UI-S1-STATIC`, `ajv`/`zod` + static `deps.json`/`state.json` viewer, zero Bedrock/email) with Phase 1 TS/`vitest`/Playwright/axe-core gates. Standard, budget and strict profiles; `pooled` tenancy default (+ `single` opt-in); secrets, licence, tenant-isolation and IaC gates; AGENTS.md | Gate 0 (Bedrock `ListInferenceProfiles` + Py 3.14 wheel/SnapStart spike + 3-account sandbox pool + Legal SOW kick-off) | One existing Doc-AI repo ported (≤ 50% hand-written app-layer code); the Phase 1 review passes after 3 deals |
| 2 Widen | `agents` (built on FAST `v0.4.2`); `data-chat`, `website-chatbot` (after the Amazon Quick evaluation) and `rag-helpdesk` recipes; `feedback`; the development loop with Pareto priors (`priors.yaml`), cadenced production-data re-evaluation and opt-in Bedrock routing/cascades; hosted `onech Blueprint` workspace (Share/SES + Bedrock/Strands-Decider System-1); runtime config; `kpi`; `multi_company` tenancy (customer account); `data` with dlt and Databricks (`delta_sharing` / SQL Warehouse) connectors; the `[voice]` extra; a fixed-price AWS Marketplace listing | Phase 1 review passed; each recipe or module needed by 3 customer groups | Each item passes its acceptance criteria in spec.md |
| 3 Platform | jsii TypeScript constructs (isolated TS 6.0 workspace) and the TypeScript runtime; `onech Desk` (`@onech/aiapps-ui`) and chat-widget packages (the five-package split); `ontology`; `byoa: true` customer-account Data Plane linking; the hardened overlay and evidence pack; the SDK feedback loop; MCP mode and the agent eval harness; `reconcile`, `kyc` and `sap-agent` recipes | Per item: 3 customer groups, a TypeScript customer project, or a signed regulated customer (for hardened) | Each item passes its acceptance criteria in spec.md |

**Phase 1 review** (after 3 deals, decision after 5):

- Presales effort: 25 days or fewer by deal 3, 20 or fewer by deal 5. Above 35 at deal 3, shrink the SDK back to a template repo.
- App-layer delivery hours at least 30% below the pre-SDK baseline for the same family, with ERP-side work excluded.
- Hand-written app-layer code at most 50% on each port, measured once per port as an acceptance check, not tracked as a KPI.
- SDK upkeep under 20% of one engineer.
- Coding agents scaffold a recipe project unaided in at least 70% of tasks; otherwise cut the agent-tooling work.

The seven-week sequence (below, and in spec.md) is the full plan. Under phased, agent-parallel delivery each item moves to the phase in the table above: the jsii base (W1) and the TypeScript runtime / `onech Desk` package (W2) move to Phase 3; W5 and W6 move to Phase 2, except `ontology`, which moves to Phase 3. The acceptance criteria in spec.md apply in the phase that builds each item.

## Seven-week sequence, mapped to phases

| Week | Content | Phase |
| --- | --- | --- |
| W1 | Monorepo (`packages/aiapps` + `packages/aiapps-cli`), parallel CI, internal package mirror; `contracts/` (`v0.x` mutable: `onech.yaml`, `step.schema.json`, `deps.json`, `onech.state/1`, `pricing`); region & pricing snapshots (`pricing sync`); `db` (`FORCE RLS` + Alembic), `tenancy`, `api`, `auth`; CLI (`discover`, `compose` + 14-case L1 matrix, `deps`, `validate`, `doctor`) | 1 (jsii CDK base → 3) |
| W2 | **Track A:** `storage` (anti-recursion prefix/tag guards), S3 events, audit, records list/export; **Track B:** Python CDK over IDP Accelerator + L2 `cdk-nag`/`cfn-guard` + CLI (`preflight`, `gate`); **Track C:** static zero-TPRM `onech Blueprint` scaffold (`shadcn/ui` + Hexel + `ajv`/`zod` + Phase 1 TS/a11y gates) | 1 (`onech Desk` UI pkg & TS runtime → 3; `kpi` → 2) |
| W3 | `llm` (Bedrock-only, budgets/per-run caps/quota), split SEA PII (`deterministic` + `LLM`), `docai` (textract, vision_llm), document sets, template Excel; `evals` gates; `preflight` (greenfield-safe) | 1 (runtime config → 2; TS clients → 3) |
| W4 | `jobs` (`StepEnvelope`, `@jobs.step`, loop circuit breakers), `hitl`; `sap` (ecc_btp_proxy, s4_odata, b1); `ControlPlane` (pooled default); CLI (`generate`, `deploy`, `eject --dry-run`, `gate --mode pr`); `doc-ai-erp` recipe; contract freeze to `v1.0` | 1 |
| W5 | `agents` (on FAST), `onech Assist` chat widget, `feedback`; `website-chatbot`, `data-chat`; Pareto `priors.yaml` & `evals.cadence` | 2 |
| W6 | `data` + Databricks connector, `multi_company` tenancy (customer account), hosted `onech Blueprint` | 2 (`ontology` → 3) |
| W7 | Harden and pilot: `gate --mode deploy`, nightly 3-stack L6 (`<30m` parallel deploy, `≤45m` total + neg preflight + `eject` + SnapStart verification), one live Doc-AI repo ported (`≤50%` hand-written) | 1 (closes Phase 1) |

Separate tracks, not in the seven weeks: BYOA cross-account Data Plane linking and the hardened blueprint, both Phase 3.

## IP boundary, open-sourcing and SOW gate

Only 3 of 83 SOWs reviewed carry an IP clause (see [verified-facts.md](verified-facts.md)). Before Deal 1, every SOW must attach the standard **3-bucket IP schedule** ([spec.md](spec.md)):

- **Customer foreground IP:** 100% customer-owned on payment.
- **Customer build graph (SDK, CDK, CLI, `contracts/`, recipes, AND UI packages):** 100% ejectable with zero 1CloudHub CodeArtifact or runtime endpoints. Start **source-available to customers** in Phase 1; publish publicly under **Apache-2.0** (*open source, not open contribution*) only after the 3-bucket SOW schedule is live, 3–5 deals stabilize `contracts/` v1, and `onech aiapps eject` passes end-to-end.
- **1CloudHub proprietary commercial IP:** Regulated compliance evidence packs (MAS/BNM/BSP/MY TIA), maintained vertical/regional domain packs, hosted Phase 2 Authoring/Compliance Workspace (static/customer-hosted remains permanent for BFSI), and the Managed AI FinOps / `priors.yaml` optimization subscription (AWS Marketplace SaaS SKU alongside fixed-price Marketplace Professional Services).

## Testing

The test plan, with pinned frameworks per layer and the Phase 1 must-pass list, is in [test-plan.md](test-plan.md). Locked versions are in [versions.md](versions.md).
