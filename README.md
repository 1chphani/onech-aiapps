# onech-aiapps

The 1CloudHub AI apps SDK: a Python runtime (`onech.aiapps`), CDK constructs with a top-level `Solution`, the `onech aiapps` CLI and Copier recipes. Its job is to stop 1CloudHub rebuilding the same 17 features in every AI delivery, running a **pooled `ControlPlane` by default** in-region (`ap-southeast-1`) with a pooled Data Plane (`FORCE RLS` + per-tenant KMS) or opt-in customer-account BYOA / dedicated single-tenant deployments.

**Status:** spec and plan only. No package code yet. Phase 1 has not started.

## What's here

| File | What it is |
| --- | --- |
| [AGENTS.md](AGENTS.md) | Compact (`<= 8 KB`) engineering & build index for coding agents (`CLAUDE.md` imports it) |
| [docs/spec.md](docs/spec.md) | The system spec: architecture, packages, configuration, inputs and outputs, data, human feedback, the SDK and CLI rules, quality gates, testing, hardening and the build plan |
| [docs/deployment-architecture.md](docs/deployment-architecture.md) | Two-plane deployment architecture for all 5 packages, 17 CDK constructs, CI/CD pipeline, and profile/phase matrices |
| [docs/roadmap.md](docs/roadmap.md) | The three phases, the gates between them and the Phase 1 review kill criteria |
| [docs/test-plan.md](docs/test-plan.md) | Test layers L0–L7 with pinned frameworks, the Phase 1 must-pass list, and the spec's Testing section |
| [docs/versions.md](docs/versions.md) | Every runtime, package, tool, template and model id, locked to the latest release as of 22 Nov 2026 |
| [docs/verified-facts.md](docs/verified-facts.md) | AWS, regulator and SOW facts the spec relies on, each checked, plus owner decisions |
| [decisions/](decisions/) | Architecture decision register (`proposed -> taken -> applied -> superseded`) |
| `pyproject.toml`, `package.json`, `tools.lock`, `.python-version`, `.nvmrc` | The version lock in machine-readable form |

## Phases at a glance

1. **Lean core** (~4 weeks, 2 engineers): one Python package, the core CLI, pooled `ControlPlane` + `FORCE RLS` tenant isolation (with `single` opt-in), and the `doc-ai-erp` recipe, built on the AWS GenAI IDP Accelerator and FAST. Done when one existing Doc-AI repo is ported and the review passes after 3 deals.
2. **Widen**: agents, chat and data recipes, feedback, `multi_company` tenancy. Each item needs 3 customer groups.
3. **Platform**: jsii/TypeScript, UI packages, ontology, BYOA Data Plane linking, the hardened overlay.

## Defaults worth knowing

- Tenancy is `pooled` by default (shared 1CloudHub `ControlPlane` + `FORCE RLS` Data Plane; see [decisions/0001-pooled-control-plane-default.md](decisions/0001-pooled-control-plane-default.md)), with `byoa: true`, `multi_company`, and dedicated `single` as opt-in modes.
- Region ap-southeast-1, `data_residency: region_only`; `global.*` inference is rejected.
- Auth is Cognito native unless the requirements name Entra ID or another IdP.
- Nothing is deployed without a requirement: `compose` builds the dependency tree from inputs and outputs, and the orphan check fails any resource with no requirement.
