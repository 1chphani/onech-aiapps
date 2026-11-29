# onech-aiapps

The 1CloudHub AI apps SDK: a Python runtime (`onech.aiapps`), CDK constructs with a top-level `Solution`, the `onech aiapps` CLI and Copier recipes. Its job is to stop 1CloudHub rebuilding the same 17 features in every AI delivery, running a **pooled `ControlPlane` by default** in-region (`ap-southeast-1`) with a pooled Data Plane (`FORCE RLS` + per-tenant KMS) or opt-in customer-account BYOA / dedicated single-tenant deployments.

**Status:** spec and plan only. No package code yet. Phase 1 has not started.

## What's here

| File | What it is |
| --- | --- |
| [docs/dependency-map.md](docs/dependency-map.md) / [dependency-map.json](docs/dependency-map.json) | Living development dependency DAG (human + machine-readable), Gate 0 prerequisites, and agent-parallel build order (updated during build) |
| [AGENTS.md](AGENTS.md) / [CLAUDE.md](CLAUDE.md) | Coding-agent entrypoint (≤ 8 KB): doc index, mandatory dependency-map protocol, pooled ControlPlane default, and architecture invariants |
| [docs/spec.md](docs/spec.md) | The system spec: architecture, packages, configuration, inputs and outputs, data, human feedback, the SDK and CLI rules, quality gates, testing, hardening and the build plan |
| [docs/deployment-architecture.md](docs/deployment-architecture.md) | Two-plane deployment architecture for all 5 packages, 17 CDK constructs, CI/CD pipeline, and profile/phase matrices |
| [docs/ux-spec.md](docs/ux-spec.md) | The UX architecture & 1CloudHub Hexel Beveled Design System (`shadcn/ui` + Radix + Vercel AI SDK, WCAG 2.2 AA/AAA palette, Hexel AI indicator, 5 surfaces) |
| [docs/designs/SITEMAP.md](docs/designs/SITEMAP.md) | Focused EGM-reviewed design specifications for each build workstream |
| [docs/roadmap.md](docs/roadmap.md) | The three phases, the gates between them and the Phase 1 review kill criteria |
| [docs/test-plan.md](docs/test-plan.md) | Test layers L0–L7 with pinned frameworks, the Phase 1 must-pass list, and the L1 compose edge-case matrix |
| [docs/versions.md](docs/versions.md) | Every runtime, package, tool, template and model id, locked to the latest release as of 22–29 Nov 2026 |
| [docs/verified-facts.md](docs/verified-facts.md) | AWS, regulator and SOW facts the spec relies on, each checked, plus owner decisions |
| [decisions/](decisions/) | Architecture decision register (`proposed -> taken -> applied -> superseded`) |
| `pyproject.toml`, `package.json`, `tools.lock`, `.python-version`, `.nvmrc` | The version lock in machine-readable form |

## Phases at a glance

1. **Lean core** (agent-parallel Tracks A/B/C, ~4–5 weeks): **Track A** thin Python runtime (`onech-aiapps` with capability extras `[db]`, `[docai]`, `[excel]`, `[sap]`, `[pii]`, `FORCE RLS` + `tenant_scope`, `tenancy`, bounded `StepEnvelope` DAG + exit-`10` custom-agent-harness refusal gate); **Track B** separate CLI (`onech-aiapps-cli`: `discover`, `compose`, `pricing sync`, `preflight`, `validate`, `generate`, `eject`, `gate --mode pr|deploy`, `doctor`, `deploy`) + jsii-safe Python CDK constructs (`Solution` + default pooled `ControlPlane`) over the AWS GenAI IDP Accelerator + `doc-ai-erp` recipe; **Track C** static zero-TPRM `onech Blueprint` (`UI-S1-STATIC`) with Phase 1 TS/a11y gates. Source-available to customers under the 3-bucket SOW IP schedule; done when one existing Doc-AI repo is ported (≤ 50% hand-written app-layer code) and the review passes after 3 deals.
2. **Widen**: agents (on FAST), chat (`onech Assist`) and data recipes (incl. Databricks Delta Sharing / SQL Warehouse), feedback, Pareto priors (`priors.yaml`) + cadenced production shadow replay + opt-in Bedrock cascades, hosted `onech Blueprint` workspace, and `multi_company` tenancy (customer account). Each item needs 3 customer groups. Public Apache-2.0 release of the customer build graph (including UI packages) follows once the 3 open-source gates pass.
3. **Platform**: jsii/TypeScript (isolated TS 6.0), `onech Desk` UI packages, ontology, `byoa: true` customer-account Data Plane linking, and the hardened regulated overlay.

## Defaults worth knowing

- Tenancy is `pooled` by default (shared 1CloudHub `ControlPlane` + `FORCE RLS` Data Plane; see [decisions/0001-pooled-control-plane-default.md](decisions/0001-pooled-control-plane-default.md)), with `byoa: true`, `multi_company`, and dedicated `single` as opt-in modes.
- Region `ap-southeast-1`, `data_residency: region_only`; all foundation models and embeddings run exclusively through **AWS Bedrock** (non-Bedrock IDs and unapproved `global.*` inference are rejected; standard profile's global chat model is an explicit, customer-signed exception in `composition.md`).
- Auth is Cognito native unless the requirements name Entra ID or another IdP.
- Nothing is deployed without a requirement: `compose` builds the dependency tree (`deps.json`) from inputs and outputs, and the orphan check fails any undeclared resource with no requirement (honoring explicit `escape_hatches:` in `onech.yaml`).
- 100% ejectable customer build graph: zero post-handover dependency on any 1CloudHub CodeArtifact mirror or runtime endpoint.
