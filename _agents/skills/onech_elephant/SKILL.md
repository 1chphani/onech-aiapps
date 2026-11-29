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

- **Narrow kit over AWS templates**: Build what AWS does not ship (SAP
  connectors, SEA PII pack, template Excel, residency/region gate) and compose
  AWS GenAI IDP Accelerator (`v0.6.15` / `cdklabs.genai-idp==0.3.1`) and FAST
  (`v0.4.2`) for the rest.
- **Region & residency**: Default `ap-southeast-1`, `data_residency:
  region_only`. Reject `global.*` inference under `region_only`; reject
  Chinese-origin models (`moonshotai.kimi-k2.5`) unless explicitly opted in via
  `models_signed_opt_in` (and never for BFSI/public sector).
- **Auth default**: `cognito_native` unless requirements supply an external IdP
  (`cognito_federated` or `oidc_direct_api` with PKCE). Missing role claim =
  deny.
- **Nothing without a requirement**: `onech aiapps compose` builds a DAG in
  `deps.json` (`onech.deps/1`); only activated capabilities emit leaves,
  constructs, IAM grants, secrets, egress, extras, or tests. Orphan check fails
  any unreferenced resource.
- **CLI contract**: Deterministic JSON to stdout when not a TTY (with
  `schema_version` and content hash), logs to stderr, never prompts without a
  TTY, exact exit-code matrix (`0, 64, 10, 11, 3, 4, 5, 6, 12, 13, 14, 15`),
  `OnechError` carries `code`, `cause`, `valid_values`, `remediation`, and
  `doc_path`.
- **Agent context budget**: Keep the shipped root `AGENTS.md` ≤ 8 KB. EGM
  designs and this skill live in `docs/designs/` and `_agents/skills/` so they
  do not bloat `AGENTS.md`.
- **No real customer data**: Never place customer documents, credentials, or
  real tenant PII in design docs, fixtures, or EGM sessions.

## EGM Workflow Conventions

- Draft focused per-workstream designs in `docs/designs/` with a clear
  `## Detailed Implementation Plan` boundary so `/egm:egm-review` can split
  Feature Spec (Stages 5–8) from Implementation Readiness (Stage 9).
- Record resolved architectural trade-offs from `/egm:egm-resolve` in
  `decisions/` once the register exists.
- Run `/egm:egm-drift-report docs/designs/` at each weekly pre-release tag.
