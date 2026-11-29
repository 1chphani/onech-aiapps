# AGENTS.md — Mandatory Engineering, Dependency-Map & Design Contract (`onech-aiapps`)

> Budget: keep this file ≤ 8 KB (enforced by `onech aiapps gate`). All AI coding agents and human contributors MUST follow this contract before modifying code or docs.

## 1. Mandatory Dependency Map & Context Protocol
1. **Before starting any task:**
   - Read [`docs/dependency-map.json`](docs/dependency-map.json) and [`docs/dependency-map.md`](docs/dependency-map.md) to identify your target node ID (e.g., `F1-CONTRACTS`, `M5a-PII-DET`, `F11-EJECT`, `UI-S1-STATIC`) and confirm every `hard` dependency is `"done"`. Set target node to `"in_progress"`.
   - Use [`docs/spec-index.json`](docs/spec-index.json) or `python3 scripts/select_context.py "<task>"` (or `gh workflow run select-context.yml -f task="..."` for Jev cloud scoring) to load only relevant sections of `docs/spec.md`.
2. **Before finishing / opening a PR:**
   - Update `docs/dependency-map.json` (`status`, `evidence_ref`, `updated_at`), update `docs/dependency-map.md` if topology changed, and verify DAG acyclicity.
   - If you edit docs, run `python3 scripts/build_spec_index.py` so `docs/spec-index.json` stays current.

## 2. Canonical Documentation & Pre-Flight Reading
- [`docs/spec.md`](docs/spec.md), [`docs/deployment-architecture.md`](docs/deployment-architecture.md), [`docs/roadmap.md`](docs/roadmap.md), [`docs/test-plan.md`](docs/test-plan.md), [`docs/tech-stack.md`](docs/tech-stack.md), [`docs/versions.md`](docs/versions.md), [`docs/verified-facts.md`](docs/verified-facts.md), [`docs/designs/SITEMAP.md`](docs/designs/SITEMAP.md), [`decisions/`](decisions/), `pyproject.toml`, `package.json`, `tools.lock` (exact pins only; never add unpinned ranges).
- **Before writing UI code:** Read [`docs/ux-spec.md`](docs/ux-spec.md), import tokens from [`design/tokens.css`](design/tokens.css) / [`design/tokens.json`](design/tokens.json) (**never hardcode hex colors**), and inspect `docs/ux-prototypes/` (`onech_ui_primitives_specimen.html`, `onech_surface1_authoring_ui.html`, `onech_surface2_desk.html`, `onech_surface3_assist.html`, `onech_surface4_studio.html`, `onech_user_journey.html`).

## 3. Non-Negotiable Architecture & Stack Invariants
- **Two-plane pooled `ControlPlane` default** ([`decisions/0001-pooled-control-plane-default.md`](decisions/0001-pooled-control-plane-default.md)): Default `aiapps.tenancy.mode: pooled` (shared 1CloudHub `ControlPlane` + pooled Data Plane with `tenant_id`, `FORCE ROW LEVEL SECURITY`, `db.tenant_scope()` via `SET LOCAL` denying `NULL` tenant, per-tenant S3 prefix + KMS context). `byoa: true`, `multi_company`, and `single` are opt-in modes. Separate `migrator` vs `app` DB role (`NOBYPASSRLS`, owns no tables).
- **Split packages & thin Lambda runtime:** `packages/aiapps` (`onech-aiapps` thin runtime) + `packages/aiapps-cli` (`onech-aiapps-cli`, never bundled in Lambda assets, `< 100 ms` `--help`). Phase 1 optional extras: `[db]` (`psycopg` dynamic/pure-Python + `alembic==1.20.1`), `[docai]`, `[excel]`, `[sap]`, `[pii]`. Library holds domain logic; CLI is a thin JSON shell (`--output human|json`, `--non-interactive`).
- **ARM64 Everywhere, CodeBuild & RDS PG `18.3-R2`:** Lambda `ARM_64` (`python3.14` + SnapStart), Node `26.13.1` LTS (`24.22.3` fallback for `jsii`), Graviton RDS `18.3-R2` (`db.t4g.*`, `pgvector` 0.8.1+, `ltree`, `alembic==1.20.1`), ARM64 CodeBuild ([`buildspec.yml`](buildspec.yml)). Never use Docker bundling in `cdk synth` (package via `uv --python-platform aarch64-manylinux_2_28 --only-binary :all:`). Never generate SQL/PGQ or Apache AGE on RDS; use `graph_nodes`/`graph_edges` + `WITH RECURSIVE` CTEs ([`migrations/`](migrations/versions/0001_init_pgvector_and_graph.py)). Streaming chat uses CloudFront OAC -> Lambda Function URL (`RESPONSE_STREAM`, outside VPC).
- **AWS Bedrock only at runtime:** Never introduce non-Bedrock model/embedding APIs in customer runtime stacks (keep external `Jev / typesafe.ai` strictly in dev context-selection tooling). Default `ap-southeast-1`, `data_residency: region_only`; reject `global.*` and unapproved `apac.*` under `region_only` at compose, synth, **and** runtime.
- **Nothing without a requirement & bounded workflows:** `Solution.from_config_file()` synthesises only constructs/extras/IAM/secrets activated in `deps.json` (`pre_generate | pre_deploy`), honoring declared `escape_hatches:`. `Workflow` runs bounded Step Functions DAGs over `StepEnvelope[T]` with loop/cost circuit breakers; cyclic/ill-defined workflows exit `10`.
- **No `M5a-PII-DET` ↔ `M6-LLM` cycle:** `M5a-PII-DET` (synchronous log scrubber) stays deterministic (regex + checksums, zero `spaCy`, zero `M6-LLM` imports); `M5b-PII-LLM` runs only in async pipelines.
- **Auth & Agent Authority:** Default `cognito_native` unless requirements name an IdP (`cognito_federated`, `oidc_direct_api`, `m2m`); missing role claim = deny. Untrusted-content agents hold zero tools; no untrusted-to-outbound path without `hitl` (`proposer != approver`).
- **Zero-TPRM `onech Blueprint` & Locked UI Stack:** Phase 1 static browser app (`UI-S1-STATIC`, zero Bedrock/email). Use `shadcn/ui` + Radix UI, Tailwind CSS v4, `lucide-react`, Vercel AI SDK, `@tanstack/react-query`, `zod`, `ajv`. **Forbidden:** Cloudscape, Deep Chat, MUI, Ant Design, Chakra UI.
- **100% Ejectable & Offline PR Gate:** Zero post-handover 1CloudHub registry/endpoint dependencies (`onech aiapps eject --dry-run`). PR CI (`onech aiapps gate --mode pr`) runs with **zero AWS credentials and zero Bedrock calls** in `< 12 min` (L0–L5b + Blueprint TS/axe-core).

## 4. Non-Negotiable Visual & UX Invariants
1. **Hexel Beveled Geometry (`border-radius: 0`):** Never use `rounded-md`/`rounded-lg`/`rounded-full` on Hexel surfaces; use chamfer classes from `design/tokens.css`.
2. **Primary CTA (`.sh-btn-primary`):** Asymmetric 2-corner `8px` bevel (top-right + bottom-left) + `3px` left accent bar.
3. **Sentence case by default:** UPPERCASE only for `10–12px` tracked table headers, kickers, acronyms, and ISO currency codes.
4. **Extensible Multi-Select:** Default multi-select with inline `+ Add other…` input.
5. **Source-Proof Grounding (`onech Desk`):** Pair extracted fields with visual/audio proof; highlight low-confidence items (amber) by default.
6. **Focus Fade (`onech Assist`):** Fade host canvas (`opacity: 0.48`, `saturate(0.82)`, `180ms ease`); flat midnight scrim for modals (no heavy blur).
7. **Draft-Only Calibration (`onech Studio`):** Never publish directly to prod; export as a Git PR gated by `onech aiapps gate`.
8. **Zero Internal Jargon in Customer UI:** Never expose `"ejectable"`, `"Bucket 2"`, `"Zero-TPRM"`, or raw YAML/JSON on customer canvases.

## 5. Verification Gates Before Opening / Updating a PR
- Verify `wc -c AGENTS.md` ≤ `8192`, update `docs/dependency-map.json`, and run `python3 scripts/build_spec_index.py --check`.
- Run `bash scripts/check-design-tokens.sh` (zero hardcoded hex, `rounded-*`, or banned jargon) and verify WCAG 2.2 AA (`@axe-core/playwright`) for UI changes.
- Licences: MIT, Apache-2.0, BSD, ISC, MIT-0, MPL-2.0 (unmodified), HPND; LGPL only under written exception (`psycopg 3` in `licences.csv`). Never add AGPL, PyMuPDF, or TruffleHog.
- Never weaken tests, bypass `onech aiapps gate`, or edit protected paths (`tests/`, `evals/`, `contracts/`, `policy.yaml`, CI) without CODEOWNERS approval.
