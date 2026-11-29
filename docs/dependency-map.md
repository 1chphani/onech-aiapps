# Development Dependency Map (`docs/dependency-map.md`)

> **Machine-Readable Source of Truth:** [dependency-map.json](dependency-map.json)  
> **Execution Model:** Agent-parallel development across **Track A** (Python Runtime), **Track B** (CLI, CDK, Recipe & Eject), and **Track C** (Frontend `onech Blueprint`) once W1 `F1-CONTRACTS` locks.  
> **Cross-References:** [spec.md](spec.md) · [roadmap.md](roadmap.md) · [test-plan.md](test-plan.md) · [ux-spec.md](ux-spec.md) · [versions.md](versions.md) · [verified-facts.md](verified-facts.md)

---

## How Coding Agents Must Use & Update This Map During Build

1. **Before starting any task:** Read [dependency-map.json](dependency-map.json) and verify every `hard` dependency in `depends_on` has `"status": "done"`. Set your target node to `"status": "in_progress"`.
2. **When finishing a task / opening a PR:**
   - Update the node's `"status"` (`"done"` or `"blocked"`), `"evidence_ref"` (PR number / commit SHA / test report), and `"updated_at"` in [dependency-map.json](dependency-map.json).
   - If implementation uncovers a **new dependency, split, or external blocker**, add/update the node and edge in [dependency-map.json](dependency-map.json) **and** sync the Mermaid diagram / table below in the same PR.
3. **CI Enforcement (`onech aiapps gate --mode pr`):** Validates that [dependency-map.json](dependency-map.json) is valid JSON, strictly acyclic (DAG check), has no dangling `depends_on` IDs, and has no node marked `done` while a `hard` dependency is `pending` or `blocked`.

---

## 1. End-to-End Hardened Dependency DAG

```mermaid
flowchart LR
  subgraph G0["Gate 0: Pre-Merge & Day-0 Verification (Parallel)"]
    G0_PR1["G0-PR1: PR #1 Fixups\nPinned deps, split extras, F11-EJECT,\nUI-S1-STATIC split, gate modes, guardrails"]
    G0_MODELS["G0-MODELS: Bedrock Live Check\nListInferenceProfiles + Pricing API\nin ap-southeast-1"]
    G0_PY314["G0-PY314: Toolchain Spike\nuv lock Py 3.14.10 wheels +\nLambda SnapStart + genai-idp 0.3.1"]
    G0_LEGAL["G0-LEGAL: 3-Bucket IP SOW\nStart T-14d + psycopg LGPL\nin licences.csv + qualified 72h CVE SLA"]
    G0_OPS["G0-OPS: Sandbox Pool\n3 leased AWS accounts in\nap-southeast-1 + SCPs/Budgets"]
  end

  subgraph P1_W1["Phase 1 W1: Kernel & Contracts"]
    F0["F0-MONOREPO\nuv + pnpm + parallel CI + tools.lock SHAs"]
    F1["F1-CONTRACTS (v0.x mutable)\nonech.yaml, deps.json, state/1,\npricing, sources, API OpenAPI"]
    F2["F2-REGIONS & F2b-PRICING\nregions/ap-southeast-1.json +\npricing/region.json + pricing sync"]
    F3["F3-CONFIG & F4-CLI-CORE\nPydantic extra=forbid, 12 exit codes"]
    F5["F5-DISCOVER\nenvironment.yaml"]
    F6["F6-COMPOSE\ndeps.json DAG, Bedrock-only,\n14-case L1 matrix"]
    F0 --> F1 --> F2 --> F3 --> F6
    F3 --> F5
    F5 -.-> F6
  end

  subgraph P1_TRACKS["Phase 1 W2-W4: Agent-Parallel Tracks (A + B + C)"]
    TA["Track A: Core Python Runtime\nM1-DB -> M2-AUTH -> M3-API -> M4-STORAGE\nM5a-PII-DET -> M6-LLM -> M5b-PII-LLM\nM7-DOCAI -> M11-EVALS\nM8-JOBS -> M9-HITL -> M10-SAP"]
    TB["Track B: CDK, CLI, Recipe & Eject\nC1-CDK-PY (IDP only; FAST to P2)\nF8-PREFLIGHT (greenfield-safe)\nF9-GENERATE -> R1-DOC-AI-ERP\nF11-EJECT -> F10a-GATE-PR"]
    TC["Track C: Frontend (Phase 1)\nUI-S1-STATIC (Zero-TPRM Blueprint,\najv/zod, zero Bedrock/Jev/email)\n+ optional onech aiapps ui bridge\n+ TS/vitest/Playwright/axe-core gates"]
  end

  subgraph P1_CLOSE["Phase 1 Close (W7 Pilot)"]
    PILOT["P1-PILOT (W7)\nF10b-GATE-DEPLOY, L6 3-stack <30m deploy\n(<=45m total + neg preflight + eject),\n1 Doc-AI repo ported (<=50%)"]
  end

  G1{"GATE-P1-REVIEW\nAfter 3 live deals\n(Kill if presales >35d)"}

  subgraph P2["Phase 2: Widen (3 Customer Groups / Item)"]
    P2A["Track 2A: Agents & Chat\nC2-CDK-AGENTS (FAST + S3 Vectors)\nM15-AGENTS -> UI-S3 (onech Assist)\nR2-WEB-CHATBOT*, R3-DATA-CHAT"]
    P2B["Track 2B: Data, Tenancy & Loops\nM12-KPI, M13-RUNTIME-CFG, M14-TENANCY-MC\nM18-DATA + CONN-DATABRICKS (PrivateLink)\nM16-FEEDBACK, M17-DEVLOOP (Priors/Cadence)\nM19-VOICE, R4-RAG-HELPDESK"]
    P2C["Track 2C: Commercial & OSS\nUI-S1-P2 (Hosted Blueprint + Share/SES +\nBedrock/Strands-Decider System-1)\nUI-S4 (Playground), AWS Marketplace\nApache-2.0 OSS Release (3 gates)"]
  end

  subgraph P3["Phase 3: Platform (Evidence / Signed Regulated Deal)"]
    P3_SDK["P3-CDK-JSII (isolated TS 6.0)\nP3-TS-RUNTIME + UI-S2 (onech Desk)"]
    P3_ENT["P3-ONTOLOGY, P3-POOLED,\nP3-HARDENED (+3-5 wks)"]
    P3_ECO["P3-SDK-FEEDBACK, P3-MCP-HARNESS,\nR5-RECONCILE, R6-KYC, R7-SAP-AGENT"]
  end

  G0_PR1 --> F0
  G0_MODELS --> F2
  G0_PY314 --> F0
  G0_PY314 --> TB
  F6 --> TA
  F6 --> TB
  F1 --> TC
  TA --> PILOT
  TB --> PILOT
  TC --> PILOT
  G0_OPS --> PILOT
  G0_LEGAL --> G1
  PILOT --> G1
  G1 -->|Pass| P2A
  G1 -->|Pass| P2B
  G1 -->|Pass| P2C
  P2A --> P3_SDK
  P2B --> P3_ENT
  P2C --> P3_ECO
```

*\*`R2-WEB-CHATBOT` also requires the Amazon Quick evaluation ([roadmap.md](roadmap.md)).*

---

## 2. Locked Architectural Boundaries (Non-Negotiable for Agents)

- **No `M5a-PII-DET` ↔ `M6-LLM` cycle:** `M5a-PII-DET` is strictly deterministic (regex + checksums, zero `spaCy`, zero `M6-LLM` imports) for synchronous API/LLM log scrubbing. `M5b-PII-LLM` (async LLM-backed ASEAN PII + optional `[pii-nlp]` extra) is used only in `M7-DOCAI`, `M18-DATA`, `M19-VOICE`, and `M16-FEEDBACK`.
- **Zero-TPRM `UI-S1-STATIC`:** Phase 1 `onech Blueprint` is a pure offline browser app (`ajv`/`zod` + static `deps.json`/`state.json` viewer + deterministic local presets). Zero Bedrock calls, zero `Jev / typesafe.ai`, zero email/Share backend. Optional `onech aiapps ui` provides a local SA CLI bridge without duplicating Python `compose` logic in TypeScript.
- **Offline PR Gate (`F10a-GATE-PR`) vs. Live Deploy Gate (`F10b-GATE-DEPLOY`):** `onech aiapps gate --mode pr` runs with zero AWS credentials and zero Bedrock calls (`< 12 min` parallel L0–L3 + L5a/L5b + static Blueprint TS/axe-core). `garak`/`PyRIT` never run on PRs.
- **Greenfield-Safe `preflight`:** Check 7 VPC probe runs only when `environment.yaml` supplies an existing `vpc_id` (otherwise in `doctor`). Check 10 `> 30d` pricing staleness fails `compose --strict`, but warns / allows `--allow-stale-pricing` on deploy so region SCPs never deadlock emergency hotfixes.
- **Phase 2 Compliance Guardrails:** `evals.cadence` never writes raw or redacted production payloads to Git PRs (aggregate metrics + `trace_id` refs only), enforces `policy.yaml` residency filters, and uses a dedicated KMS/TTL replay buffer wired to `delete_subject()`. Bedrock cascades auto-disable under `region_only` unless a compliant in-region small model is verified. Databricks Check 9 runs a 1-row in-VPC Unity Catalog read and defaults `strict`/`hardened` to `databricks-sql-connector` over PrivateLink if Delta Sharing pre-signed S3 URLs fail.

---

## 3. Agent-Parallel Phase 1 Schedule

| Window | Track A (Python Runtime & Doc-AI) | Track B (CLI, CDK, Recipe & Eject) | Track C (Static `onech Blueprint`) | External / Ops Parallel Track |
| --- | --- | --- | --- | --- |
| **Gate 0** | `G0-PY314` (`uv lock` Py 3.14.10 wheels + SnapStart + `genai-idp` synth) | `G0-PR1` (PR #1 fixups) + `G0-MODELS` (Bedrock + Pricing API check) | — | `G0-LEGAL` (3-bucket SOW + `licences.csv`) + `G0-OPS` (3 AWS sandbox accounts) |
| **W1** | `F0-MONOREPO`, `F1-CONTRACTS` (`v0.x` mutable), `M1-DB`, `M2-AUTH`, `M3-API` | `F2-REGIONS`, `F2b-PRICING`, `F3-CONFIG`, `F4-CLI-CORE`, `F5-DISCOVER`, `F6-COMPOSE` (+ 14-case L1 matrix) | — | Parallel CI (`L0`–`L5a/b` `<12m`) |
| **W2–W3** | `M4-STORAGE` → `M5a-PII-DET` → `M6-LLM` → `M5b-PII-LLM` → `M7-DOCAI` → `M11-EVALS` | `C1-CDK-PY` (IDP only, BDA off) + L2 `cdk-nag`/`cfn-guard` + `F8-PREFLIGHT` | `UI-S1-STATIC` + Phase 1 `tsc`/`eslint`/`vitest`/Playwright/axe-core | Nightly sandbox smoke test |
| **W4** | `M8-JOBS` → `M9-HITL` → `M10-SAP` | `F9-GENERATE` → `R1-DOC-AI-ERP` → `F11-EJECT` → `F10a-GATE-PR` | Optional local SA bridge (`onech aiapps ui`) + E2E a11y | Contract freeze to `v1.0` |
| **W7** | Reconverge: `F10b-GATE-DEPLOY`, nightly 3-stack L6 (`<30m` deploy / `≤45m` total + neg preflight + `eject`), port 1 Doc-AI repo (`≤50%` hand-written) | Reconverge on Pilot & Deal 1 handoff | Static bundle verified offline | `G0-LEGAL` signed before Deal 1 → 3 Deals → `GATE-P1-REVIEW` |
