# onech-aiapps

The 1CloudHub AI apps SDK: a Python runtime (`onech.aiapps`), CDK constructs with a top-level `Solution`, the `onech aiapps` CLI and Copier recipes. Its job is to stop 1CloudHub rebuilding the same 17 features in every AI delivery, while keeping each customer's deployment single-tenant in their own AWS account and in-region (ap-southeast-1 by default).

**Status:** spec and plan only. No package code yet. Phase 1 has not started.

## What's here

| File | What it is |
| --- | --- |
| [docs/spec.md](docs/spec.md) | The system spec: architecture, packages, configuration, inputs and outputs, data, human feedback, the SDK and CLI rules, quality gates, testing, hardening and the build plan |
| [docs/roadmap.md](docs/roadmap.md) | The three phases, the gates between them and the Phase 1 review kill criteria |
| [docs/test-plan.md](docs/test-plan.md) | Test layers L0–L7 with pinned frameworks, the Phase 1 must-pass list, and the spec's Testing section |
| [docs/versions.md](docs/versions.md) | Every runtime, package, tool, template and model id, locked to the latest release as of 22 Nov 2026 |
| [docs/verified-facts.md](docs/verified-facts.md) | AWS, regulator and SOW facts the spec relies on, each checked, plus owner decisions |
| `pyproject.toml`, `package.json`, `tools.lock`, `.python-version`, `.nvmrc` | The version lock in machine-readable form |

## Phases at a glance

1. **Lean core** (~4–5 weeks, 2 engineers: W1–W4 + W7): thin Python runtime (`onech-aiapps` with capability extras), separate CLI (`onech-aiapps-cli`), bounded `StepEnvelope` DAG + exit-`10` custom-agent-harness refusal gate, jsii-safe Python CDK constructs, and the `doc-ai-erp` recipe over the AWS GenAI IDP Accelerator and FAST. Done when one existing Doc-AI repo is ported (≤ 50% hand-written app-layer code) and the review passes after 3 deals.
2. **Widen**: agents, chat and data recipes, feedback, multi_company tenancy. Each item needs 3 customer groups.
3. **Platform**: jsii/TypeScript, UI packages, ontology, pooled tenancy, the hardened overlay.

## Defaults worth knowing

- Region `ap-southeast-1`, `data_residency: region_only`; `global.*` inference is rejected (standard profile's global chat model is an explicit, customer-signed exception in `composition.md`).
- Auth is Cognito native unless the requirements name Entra ID or another IdP.
- Nothing is deployed without a requirement: `compose` builds the dependency tree from inputs and outputs, and the orphan check fails any undeclared resource with no requirement (honoring explicit `escape_hatches:` in `onech.yaml`).
