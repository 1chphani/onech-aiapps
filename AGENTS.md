# AGENTS.md — `onech-aiapps` Engineering & Build Index

> Context budget: keep this file `<= 8 KB` (enforced by `onech aiapps gate`).

## 1. Repository Overview
`onech-aiapps` is the 1CloudHub AI apps SDK: Python runtime (`onech.aiapps`), CLI (`onech aiapps`), CDK constructs (`Solution`), TypeScript runtime (`@onech/aiapps`), UI/chat packages, and Copier recipes.
**Current status:** spec and plan only; Phase 1 has not started.

### Source-of-Truth Documents
- [docs/spec.md](docs/spec.md) — Full system specification, module contracts, CLI rules, gates, hardening.
- [docs/deployment-architecture.md](docs/deployment-architecture.md) — Two-plane deployment topology, all 17 CDK constructs, CI/CD, profile/phase matrices.
- [docs/roadmap.md](docs/roadmap.md) — Phases 1–3, gates, Phase 1 review kill criteria.
- [docs/test-plan.md](docs/test-plan.md) — Test layers L0–L7, pinned frameworks, Phase 1 must-pass list.
- [docs/versions.md](docs/versions.md) — Exact version lock (mirrors `pyproject.toml`, `package.json`, `tools.lock`, `.python-version`, `.nvmrc`).
- [docs/verified-facts.md](docs/verified-facts.md) — Verified AWS regional/language facts, SEA regulator rules, SOW IP rules.
- [decisions/](decisions/) — Architecture Decision Records (`proposed -> taken -> applied -> superseded`). All `taken` decisions must be applied before release.

## 2. Deployment Architecture Invariants (Do Not Violate)
1. **Two-plane topology with pooled `ControlPlane` default** ([decisions/0001-pooled-control-plane-default.md](decisions/0001-pooled-control-plane-default.md)):
   - **Plane A (1CloudHub, `ap-southeast-1`)**: Monorepo CI, AWS CodeArtifact (PyPI + npm mirror), ephemeral nightly Sandbox accounts, opt-in SDK feedback triage, and the **default pooled `ControlPlane`** (tenant registry, audited onboarding, metering, server-side quotas).
   - **Plane B (Data Plane, `ap-southeast-1` default)**: Managed AWS services only, synthesised via one top-level `Solution(self, id)` CDK construct reading `onech.yaml` and `deps.json`. Runs as a pooled Data Plane (`FORCE RLS`, per-tenant S3 prefix + KMS context) by default, with `byoa: true` (customer-account Data Plane), `multi_company`, and `single` as opt-in modes.
2. **Nothing without a requirement**: `Solution` synthesises only constructs, VPC endpoints, IAM grants, secrets, egress rules, and extras activated in `deps.json`. Any orphan resource fails `onech aiapps gate`.
3. **Residency & region gate**: Default `ap-southeast-1`, `data_residency: region_only`. `global.*` inference is rejected under `region_only` and off by default for BFSI. Runtime model resolver enforces residency on every call, not just at synth.
4. **Database & tenant isolation**: Deterministic resource names; `RemovalPolicy.RETAIN` (`gate` exits `15` on stateful replace without `--allow-replace`). Separate `migrator` role vs `app` role (`NOBYPASSRLS`, owns no tables). Every SDK table has `tenant_id` + `FORCE ROW LEVEL SECURITY`; `db.tenant_scope()` uses `SET LOCAL` and denies `NULL` tenant.
5. **Auth default**: `cognito_native` unless requirements supply an IdP (`cognito_federated` or `oidc_direct_api` with PKCE). Missing role/group claim = deny.
6. **SEA language routing**: Textract has no TH/VI/MS/ID/TL; use `docai.engine: vision_llm` for those languages, handwriting, and non-English expense. Comprehend/Transcribe PII redaction is EN-only for SEA; use the SDK custom recogniser (Presidio + SEA pattern pack + LLM).
7. **Agent authority (checked at `cdk synth`)**: Every tool declares `read | write | outbound`. Untrusted-content agents hold zero tools. No untrusted-to-outbound path without a `hitl` human approval step (`proposer != approver`).
8. **No servers, no standing creds, no telemetry**: AWS managed services only. Secrets by Secrets Manager ARN only. Zero automatic telemetry to 1CloudHub.

## 3. Pinned Toolchain & Licence Rules
- **Runtimes**: Python `3.14.10` (`python3.14` Lambda + SnapStart), Node.js `24.22.3 LTS` (`nodejs24.x`), TypeScript `6.0.3` (required by `jsii 6.0.25`; do not bump to TS 7), `aws-cdk-lib 2.278.0`.
- **Exact pins only**: Never use version ranges; upgrades are deliberate PRs updating `docs/versions.md`, `pyproject.toml`, `package.json`, and `tools.lock` together.
- **Licences**: MIT, Apache-2.0, BSD, ISC, MIT-0, MPL-2.0 (unmodified), HPND. LGPL allowed **only** under written exception (unmodified, dynamically linked, listed in `licences.csv`: currently `psycopg 3`). Never add AGPL, fair-code, ELv2, PyMuPDF (use `pypdfium2`), or TruffleHog.
- **Contracts**: JSON Schema & OpenAPI files in `contracts/` are the source of truth; Pydantic models and TS types are generated from them. Contract changes require a version bump.

## 4. Agent Workflow & Guardrails
- **Golden path**: `discover -> compose -> deps -> preflight -> generate -> gate -> deploy`.
- **Validate every edit**: Run `onech aiapps validate` after config/schema edits. Every `OnechError` must include code, cause, valid values, fix, and doc path.
- **CLI rules**: Library holds logic; CLI is a thin JSON shell (`--output json` with `schema_version`, deterministic, no interactive prompts without TTY). CLI exits `12` if invoked inside Lambda/ECS or for laptop deploys outside `sandbox`.
- **PR test budget**: L0–L5 must finish in `< 15 min` with **zero AWS credentials and zero Bedrock calls** (`moto`, `botocore.stub.Stubber`, recorded Converse fixtures, `testcontainers` Postgres). Real AWS/Bedrock runs nightly (L6/L7) in leased sandbox accounts.
- **Protected paths**: Never weaken or bypass `tests/`, `evals/`, `contracts/`, `policy.yaml`, `cdk-nag` suppressions, or CI workflows (locked via `CODEOWNERS`).
- **3-customer-group rule**: Only capabilities needed by 3+ distinct customer groups enter the SDK (cross-cutting controls exempt). Never put customer names or deal-specific logic in SDK code.
