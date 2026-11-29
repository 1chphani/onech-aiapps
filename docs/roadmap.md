# Roadmap

onech-aiapps is built in three phases. Parts with proven reuse ship first, and each later part waits for evidence from real deals. The full design is in [spec.md](spec.md); the build plan there is the source of truth, and this page summarises it.

```mermaid
flowchart LR
  P1["Phase 1 · Lean core<br/>~4 weeks, 2 engineers<br/>doc-ai-erp on IDP Accelerator + FAST"] -->|Phase 1 review passes| P2["Phase 2 · Widen<br/>agents, chat and data recipes,<br/>multi_company tenancy"]
  P2 -->|per item: 3 customer groups| P3["Phase 3 · Platform<br/>jsii/TS, UI packages, ontology,<br/>pooled tenancy, hardened overlay"]
  P1 -.->|review fails| K["Shrink to a template repo"]
```

## Why phased

A 22 Nov 2026 review found 17 features rebuilt 95 times across 15 repos, and found that AWS's own templates (IDP Accelerator, FAST, GenU, AgentCore) already cover about 55–65% of the spec. So the kit is narrow: build what AWS does not ship (SAP connectors, the SEA PII pack, template Excel, the residency and region gate, bounded pipeline envelopes) and assemble the AWS templates for the rest. Pooled tenancy, ontology, jsii/TypeScript, the hardened overlay and the feedback loop are deferred until deals prove the need.

| Phase | Scope | Gate to start | Done when |
| --- | --- | --- | --- |
| 1 Lean core (about 4–5 weeks, 2 engineers: W1–W4 + W7) | Thin Python runtime (`onech-aiapps`, with optional extras `[db]`, `[docai]`, `[excel]`, `[sap]`, `[pii]`) and separate CLI package (`onech-aiapps-cli`): `db`, `api`, `auth` (Cognito by default), `storage`, audit, records list and export, `llm` with budgets/per-run caps and token tracking, `docai` (textract \| vision\_llm), `hitl`, `jobs` (bounded `StepEnvelope` DAG + circuit breakers), `sap`, `evals` gate. SEA PII pack, template Excel, residency/region gate, and scope refusal gate (exit `10` for cyclic/ill-defined workflows). CLI: `discover`, `compose` (with `deps`), `preflight`, `validate`, `generate`, `gate`, `doctor`, `deploy`. jsii-safe Python CDK constructs over the IDP Accelerator and FAST. The `doc-ai-erp` recipe. Standard, budget and strict profiles; single tenancy; secrets, licence and IaC gates; AGENTS.md | None | One existing Doc-AI repo ported; the Phase 1 review passes after 3 deals |
| 2 Widen | `agents`; `data-chat`, `website-chatbot` (after the Amazon Quick evaluation) and `rag-helpdesk` recipes; `feedback`; the development loop; runtime config; `kpi`; multi\_company tenancy; `data` with the dlt connectors; the `[voice]` extra; a fixed-price AWS Marketplace listing | Phase 1 review passed; each recipe or module needed by 3 customer groups | Each item passes its acceptance criteria in spec.md |
| 3 Platform | jsii TypeScript constructs and the TypeScript runtime; UI and chat-widget packages (the five-package split); `ontology`; pooled tenancy, ControlPlane and BYOA; the hardened overlay and evidence pack; the SDK feedback loop; MCP mode and the agent eval harness; `reconcile`, `kyc` and `sap-agent` recipes | Per item: 3 customer groups, a TypeScript customer project, or a signed regulated customer (for hardened) | Each item passes its acceptance criteria in spec.md |

**Phase 1 review** (after 3 deals, decision after 5):

- Presales effort: 25 days or fewer by deal 3, 20 or fewer by deal 5. Above 35 at deal 3, shrink the SDK back to a template repo.
- App-layer delivery hours at least 30% below the pre-SDK baseline for the same family, with ERP-side work excluded.
- Hand-written app-layer code at most 50% on each port, measured once per port as an acceptance check, not tracked as a KPI.
- SDK upkeep under 20% of one engineer.
- Coding agents scaffold a recipe project unaided in at least 70% of tasks; otherwise cut the agent-tooling work.

The seven-week sequence (below, and in spec.md) is the full plan. Under phased delivery each item moves to the phase in the table above: the jsii base (W1) and the TypeScript runtime (W2) move to Phase 3; W5 and W6 move to Phase 2, except `ontology`, which moves to Phase 3. The acceptance criteria in spec.md apply in the phase that builds each item.

## Seven-week sequence, mapped to phases

| Week | Content | Phase |
| --- | --- | --- |
| W1 | Monorepo, CI, CodeArtifact; region snapshot and validator; `db`, `api`, `auth`; contracts (`step.schema.json`, `onech.yaml`); CLI (`discover`, `compose`, `deps`, `validate`, `doctor`) | 1 (jsii CDK base → 3) |
| W2 | `storage` (anti-recursion prefix/tag guards), S3 events, audit; records list and export; CLI (`preflight`, `gate`); `kpi` | 1 (Cloudscape shell and TS runtime → 3; `kpi` → 2) |
| W3 | `llm` with budgets, per-run caps and quota; `docai` (textract, vision_llm), document sets, template Excel; `evals` gates | 1 (runtime config → 2; TS clients → 3) |
| W4 | `jobs` (`StepEnvelope`, `@jobs.step`, loop circuit breakers), `hitl`; `sap` (ecc_btp_proxy, s4_odata, b1); CLI (`generate`, `deploy`); `doc-ai-erp` recipe | 1 |
| W5 | `agents`, chat widget, `feedback`; `website-chatbot`, `data-chat` | 2 |
| W6 | `data`, multi_company tenancy | 2 (`ontology` → 3) |
| W7 | Harden and pilot: nightly stacks, all gates (L0–L5), SnapStart verification, one live Doc-AI repo ported | 1 (closes Phase 1) |

Separate tracks, not in the seven weeks: pooled tenancy (control plane, metering, BYOA) and the hardened blueprint, both Phase 3.

## Before upstreaming customer work

Only 3 of 83 SOWs reviewed carry an IP clause. A background-IP clause must be in the SOW before any customer-derived code goes into the SDK. See [verified-facts.md](verified-facts.md).

## Testing

The test plan, with pinned frameworks per layer and the Phase 1 must-pass list, is in [test-plan.md](test-plan.md). Locked versions are in [versions.md](versions.md).
