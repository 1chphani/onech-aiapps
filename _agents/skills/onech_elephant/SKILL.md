---
name: onech-elephant
description: >-
  Project context loader for onech-aiapps (1CloudHub AI apps SDK). Use when
  brainstorming, drafting, reviewing, or resolving designs for onech-aiapps so
  the Elephant stays grounded in the master spec, phased roadmap, locked
  versions, and non-negotiable residency/auth/gate defaults.
---

# onech-aiapps Elephant Context

Load these authoritative sources before drafting or revising any design in this
repository:

1. **System specification**: [docs/spec.md](../../../docs/spec.md) — full
   architecture, module contracts, `onech.yaml` schema, CLI exit codes, quality
   gates, and agentic development rules.
2. **Phased roadmap & kill criteria**: [docs/roadmap.md](../../../docs/roadmap.md) —
   Phase 1 (Lean core, ~4 weeks, 2 engineers), Phase 2 (Widen), Phase 3
   (Platform). **Never pull Phase 2/3 items into a Phase 1 design** (for example:
   jsii/TypeScript, `agents`, `kpi`, `ontology`, `multi_company`/`pooled`
   tenancy, runtime config UI, or the hardened overlay).
3. **Locked versions**: [docs/versions.md](../../../docs/versions.md),
   [pyproject.toml](../../../pyproject.toml),
   [package.json](../../../package.json), [tools.lock](../../../tools.lock). All
   dependencies are exact pins—never introduce unpinned ranges or unapproved
   packages (especially licence traps: PyMuPDF, Marker weights, MinerU, Open
   WebUI, Dify).
4. **Verified AWS & regulatory facts**:
   [docs/verified-facts.md](../../../docs/verified-facts.md) — checked AWS
   service/model availability in `ap-southeast-1`, SOW IP constraints, and
   regulator notes.
5. **Test plan**: [docs/test-plan.md](../../../docs/test-plan.md) — layers L0–L7
   and the Phase 1 must-pass list.
6. **Design index**: [docs/designs/SITEMAP.md](../../../docs/designs/SITEMAP.md)
   — active and archived per-workstream design specs.
7. **Contracts & decisions (once created)**: `contracts/` (language-neutral JSON
   Schema + OpenAPI source of truth) and `decisions/` (decision register:
   `proposed -> taken -> applied -> superseded`).
8. **Fast context selection (cloud agents)**: Before reading large docs like
   `docs/spec.md` (152 KB), run:
   ```sh
   python3 scripts/select_context.py "<short task description>"
   ```
   It reads [docs/spec-index.json](../../../docs/spec-index.json) (108 indexed
   sections) and scores candidates using TypeSafe AI (`jev-latest`) when
   `TYPESAFE_API_KEY` is set in the environment, or falls back to local lexical
   scoring offline. Refresh the index after doc edits with
   `python3 scripts/build_spec_index.py`.

## Non-Negotiable Architectural Defaults

Keep these invariants in every design:

- **Two-plane pooled `ControlPlane` default** ([decisions/0001-pooled-control-plane-default.md](../../../decisions/0001-pooled-control-plane-default.md)): Default `aiapps.tenancy.mode: pooled` (shared 1CloudHub `ControlPlane` + pooled Data Plane with `tenant_id`, `FORCE ROW LEVEL SECURITY`, `db.tenant_scope()` via `SET LOCAL` denying `NULL` tenant, per-tenant S3 prefix + KMS context). `byoa: true`, `multi_company`, and `single` are opt-in.
- **Split Python packages & ARM64/RDS PG `18.3-R2`**: `packages/aiapps` (`onech-aiapps` thin Lambda runtime with extras `[db]` (`psycopg` + `alembic==1.20.1`), `[docai]`, `[excel]`, `[sap]`, `[pii]`) + `packages/aiapps-cli` (`onech-aiapps-cli`, never bundled in Lambda assets). Lambda `ARM_64` (`python3.14`), Node `26.13.1` LTS, RDS PG `18.3-R2` (`pgvector`/`ltree` + `graph_nodes`/`graph_edges`), ARM64 CodeBuild (`buildspec.yml`).
- **Narrow kit over AWS templates**: Build what AWS does not ship (SAP connectors, SEA PII pack, template Excel, residency/region gate, `StepEnvelope` circuit breakers, pooled `ControlPlane`) and compose AWS GenAI IDP Accelerator (`v0.6.15` / `cdklabs.genai-idp==0.3.1`) for the rest (`FAST` moves to Phase 2).
- **Region & residency**: Default `ap-southeast-1`, `data_residency: region_only`. AWS Bedrock only at runtime (keep external `Jev / typesafe.ai` strictly in dev context-selection tooling). Reject `global.*` inference under `region_only`; reject Chinese-origin models (`moonshotai.kimi-k2.5`) unless opted in via `models_signed_opt_in` (never for BFSI/public sector).
- **Auth default**: `cognito_native` unless requirements supply an external IdP (`cognito_federated`, `oidc_direct_api` with PKCE, or `m2m`). Missing role claim = deny.
- **Nothing without a requirement**: `onech aiapps compose` builds a DAG in `deps.json` (`onech.deps/1`, split `pre_generate | pre_deploy`); only activated capabilities emit leaves, constructs, IAM grants, secrets, egress, extras, or tests. Orphan check fails any unreferenced resource (honoring `escape_hatches:`).
- **CLI contract**: Library holds domain logic; CLI is a thin shell (`--output human|json`, `--non-interactive`, deterministic JSON with `schema_version` and `content_hash`, logs to stderr, full exit-code matrix `0, 1, 3, 4, 5, 6, 7, 10, 11, 12, 13, 14, 15, 64, 130`, `< 100 ms` `--help`).
- **Agent context budget**: Keep root `AGENTS.md` ≤ 8 KB. Follow the mandatory `docs/dependency-map.json` read/update protocol on every task.
- **No real customer data**: Never place customer documents, credentials, or real tenant PII in design docs, fixtures, or EGM sessions.

## EGM Workflow Conventions

- Draft focused per-workstream designs in `docs/designs/` with a clear
  `## Detailed Implementation Plan` boundary so `/egm:egm-review` can split
  Feature Spec (Stages 5–8) from Implementation Readiness (Stage 9).
- Record resolved architectural trade-offs from `/egm:egm-resolve` in
  `decisions/` once the register exists.
- Run `/egm:egm-drift-report docs/designs/` at each weekly pre-release tag.
