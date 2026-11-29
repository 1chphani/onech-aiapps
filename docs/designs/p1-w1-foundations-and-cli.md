# Phase 1 · W1: Foundations, Contracts, Core Runtime (`config`, `db`, `api`, `auth`), and Core CLI (`discover`, `compose`, `deps`, `validate`)

- **Status:** Reconciled with PRs #1, #3, #4, #5 (ready for Phase 1A execution)
- **Phase / Slice:** Phase 1 — Lean Core, Week 1 ([docs/roadmap.md](../roadmap.md#L34-L45))
- **Authoritative References:**
  - [docs/spec.md](../spec.md) & [docs/deployment-architecture.md](../deployment-architecture.md)
  - [docs/tech-stack.md](../tech-stack.md) & [docs/dependency-map.md](../dependency-map.md)
  - [decisions/0001-pooled-control-plane-default.md](../../decisions/0001-pooled-control-plane-default.md)
  - [docs/versions.md](../versions.md) & [pyproject.toml](../../pyproject.toml) (pinned dependencies)
  - [docs/test-plan.md](../test-plan.md) (L0–L5b, Phase 1 must-pass list)

> [!IMPORTANT]
> **Reconciled Architecture Delta (overrides earlier single-package / single-tenancy / raw-SQL text below):**
> 1. **Workspace & Package Split:** `uv` workspace has two Python packages: `packages/aiapps` (`onech-aiapps` thin runtime with extras `[db]`, `[docai]`, `[excel]`, `[sap]`, `[pii]`) and `packages/aiapps-cli` (`onech-aiapps-cli`, never bundled in Lambda assets, `< 100 ms` `--help`).
> 2. **Pooled `ControlPlane` Default in Phase 1:** Per `decisions/0001-pooled-control-plane-default.md`, `aiapps.tenancy.mode: pooled` + `FORCE ROW LEVEL SECURITY` + `onech.aiapps.tenancy` are in Phase 1 (`single` is opt-in). W1 dependency pins ADR is numbered `decisions/0002-w1-dependency-pins.md`.
> 3. **Migrations & DB:** Use **Alembic `1.20.1`** (`alembic.ini` + `migrations/` over RDS PostgreSQL `18.3-R2` with `pgvector`/`ltree`) instead of a custom raw-SQL migration runner.
> 4. **CLI & Contracts:** Add `contracts/v1/step.schema.json` and `contracts/v1/state.schema.json` (`onech.state/1`), split `deps.json` blocking leaves into `pre_generate | pre_deploy`, use canonical flags `--output human|json` and `--non-interactive`, and cover the full 15-code exit matrix (`0, 1, 3, 4, 5, 6, 7, 10, 11, 12, 13, 14, 15, 64, 130`).
> 5. **Existing Repo Files:** `AGENTS.md`, `CLAUDE.md`, `alembic.ini`, `migrations/`, `infra/`, `buildspec.yml`, and `docs/dependency-map.json` are already present at repo root.

---

## Problem Statement

1CloudHub has rebuilt 17 common AI-app features 95 times across 15 customer
repositories ([docs/roadmap.md](../roadmap.md#L14)). Before any higher-level
Phase 1 module (`storage`, `llm`, `docai`, `hitl`, `sap`) or the `doc-ai-erp`
recipe can be built, the repository needs a deterministic foundation:

1. A `uv`-managed monorepo layout and fast PR CI (`L0`, `L1`, `L3`, and `L5`
   Postgres testcontainers, with zero AWS credentials) enforcing version-locked
   dependencies, secrets scanning, and licence checks.
2. Language-neutral JSON Schemas in `contracts/v1/` and a strict
   `onech.aiapps.config` Pydantic layer so runtime, CLI, and CDK share one
   validated configuration model (`onech.yaml`).
3. A region/residency snapshot (`regions/ap-southeast-1.json`) and validator
   that enforces `data_residency: region_only` (and its legacy `sg_only` alias),
   blocks forbidden `global.*` or unapproved Chinese-origin models, and enforces
   the 60-day model EOL gate.
4. Core runtime primitives (`db`, `api`, `auth`) covering Postgres connections,
   numbered SQL migrations/seeds, Powertools REST resolution with RFC 7807
   errors and RBAC, and Cognito/OIDC/M2M JWT principal resolution.
5. Stage 0–1 library modules (`discover`, `compose`, `deps`, `validate`) wrapped
   by a thin `onech aiapps` CLI that builds the requirement-driven dependency
   DAG (`deps.json`), enforces "nothing without a requirement" (orphan check),
   and emits deterministic, schema-validated JSON for both humans and coding
   agents.

## Goals & Non-Goals

### Goals (W1)

- Establish the `uv` virtual workspace layout under `packages/aiapps/`,
  `contracts/v1/`, `regions/`, `decisions/`, `licences.csv`, and `tests/`, plus
  root `AGENTS.md` (≤ 8 KB) and PR GitHub Actions workflow.
- Resolve and lock three missing Phase 1A runtime/build pins in
  `docs/versions.md`, `pyproject.toml`, and `uv.lock` (recorded in
  `decisions/0001-w1-dependency-pins.md`): `PyYAML` (MIT), `PyJWT` (MIT) +
  `cryptography` (Apache-2.0/BSD), and `hatchling` (MIT) as the PEP 517 build
  backend.
- Define canonical Draft 2020-12 JSON Schemas in `contracts/v1/` for
  `onech.yaml`, `requirements.yaml`, `environment.yaml`, `policy.yaml`,
  `customer.json`, `deps.json` (`onech.deps/1`), `bom.json`, `gaps.yaml`,
  `cli-envelope`, and `OnechError`.
- Implement `onech.aiapps.errors` (`OnechError` with structured remediation,
  12-code `ExitCode` enum, and explicit `http_status`) and
  `onech.aiapps.config` (strict Pydantic v2 models with `extra="forbid"`,
  profile defaults, environment overlay merge, and region/residency/EOL
  validation against `regions/<region>.json`).
- Implement `onech.aiapps.db` (`connect()`, numbered SQL `migrate()` with
  rollback and seed support, `tenant_scope(conn, tenant_id)` transaction
  helper).
- Implement `onech.aiapps.auth` (RS256/ES256 JWKS JWT verification & `Principal`
  extraction for `cognito_native`, `cognito_federated`, `oidc_direct_api`, and
  `m2m`; Cognito admin helpers `list_users`, `invite`, `set_groups`, `disable`).
- Implement `onech.aiapps.api` (`app()` wrapping `aws-lambda-powertools`
  `APIGatewayRestResolver`, `require_role()`, `current_user()`, `paginate()`,
  RFC 7807 error responses, `x-request-id` propagation).
- Keep all domain logic in library modules (`onech.aiapps.discover`,
  `onech.aiapps.deps`, `onech.aiapps.compose`, `onech.aiapps.validate`) and
  expose a thin `onech aiapps` Typer CLI (`discover`, `compose`, `deps`,
  `validate`, `schema`, `describe`) with `--output json|text` and `--dry-run`.
- Pass L0 (`ruff`, `pyright`, `sqlfluff`, `detect-secrets`, `pip-licenses`,
  `uv lock --check`, `AGENTS.md` ≤ 8 KB), L1 (unit + Hypothesis property tests
  + contract tests), L3 (CLI golden JSON, 12-code exit matrix, run-twice
  byte-identical determinism), and L5 (`db` testcontainers Postgres suite) in
  PR CI without AWS credentials.

### Non-Goals (Deferred Out of W1)

- **No jsii / TypeScript packages** (`aiapps-ts`, `aiapps-cdk`, `aiapps-ui`,
  `aiapps-chat-widget`) — deferred to Phase 3 per
  [docs/roadmap.md](../roadmap.md#L22).
- **No OpenAPI endpoint contracts or Pydantic codegen** — W1 uses hand-authored
  JSON Schemas in `contracts/v1/` with bidirectional contract tests and a CI
  schema-version check; OpenAPI schemas (for L5 `schemathesis`) are introduced
  in W2 when `records`/`export` REST endpoints are implemented.
- **No `storage`, `audit`, `records`, or CSV/Excel `export`** — W2.
- **No `llm`, `docai`, `evals`, `jobs`, `hitl`, `sap`, or CDK constructs** —
  W3–W4.
- **No `preflight`, `generate`, `doctor`, or full `gate` orchestration** —
  W4/W7.
- **No `hardened` runtime/CDK controls** — deferred to Phase 3; W1 only
  validates the `hardened: true` → `profile == "strict"` schema rule.
- **No `multi_company` FORCE RLS or `pooled` tenancy** — Phase 2/3. W1
  implements `single` tenancy only, while reserving `tenant_scope(conn,
  tenant_id)` so W2+ code keeps the same call signature.
- **No Phase 2/3 `onech.yaml` sections** (`voice`, `runtime_config`, `kpi`,
  `feedback`, `data`, `ontology`) — rejected under `additionalProperties: false`
  in W1 and added via minor schema version bumps when those phases start.
- **No CodeArtifact publishing automation** — W1 produces buildable wheels via
  `uv`; live CodeArtifact publishing is wired in W2/W7.

---

## Proposed Architecture

### Component Layout

Per [docs/spec.md](../spec.md#L818), **the library holds all domain logic and
the CLI is a thin shell over it** so nothing enforced in the CLI can be bypassed
by calling the library directly.

```text
onech-aiapps/
├─ AGENTS.md                           # ≤ 8 KB compact agent index
├─ licences.csv                        # Approved licences + psycopg 3 LGPL exception
├─ uv.lock                             # Locked workspace dependency graph
├─ .github/workflows/ci.yml            # PR CI: L0, L1, L3, L5 (no AWS creds)
├─ contracts/v1/                       # Language-neutral JSON Schemas (source of truth)
│  ├─ onech.schema.json
│  ├─ requirements.schema.json
│  ├─ environment.schema.json
│  ├─ policy.schema.json
│  ├─ customer.schema.json
│  ├─ deps.schema.json
│  ├─ bom.schema.json
│  ├─ gaps.schema.json
│  ├─ cli-envelope.schema.json
│  └─ error.schema.json
├─ regions/
│  └─ ap-southeast-1.json              # Verified service + model availability snapshot
├─ decisions/
│  ├─ README.md                        # Decision register conventions
│  └─ 0001-w1-dependency-pins.md       # Record for PyYAML, PyJWT, cryptography, hatchling
├─ packages/
│  └─ aiapps/
│     ├─ pyproject.toml                # Workspace member: onech-aiapps
│     └─ src/onech/aiapps/
│        ├─ __init__.py
│        ├─ py.typed
│        ├─ errors.py                  # OnechError + ExitCode enum (12 codes) + http_status
│        ├─ config/                    # Pydantic models, Money codec, profiles, overlays, region validator
│        ├─ db/                        # psycopg 3 connect, numbered migrations/seeds, tenant_scope
│        ├─ auth/                      # Principal, JWKS JwtVerifier, Cognito admin ops
│        ├─ api/                       # Powertools resolver wrapper, RBAC, RFC 7807, paginate
│        ├─ discover/                  # AccountScanner protocol, fallback ladder -> environment.yaml
│        ├─ deps/                      # Declarative capability catalog, DAG builder, orphan check, waive
│        ├─ compose/                   # Stage 1 resolver -> onech.yaml, deps.json, gaps.yaml, bom.json, composition.md
│        ├─ validate/                  # Config, region, AGENTS.md budget, and orphan checks
│        └─ cli/                       # Thin Typer shell + canonical JSON envelope renderer
└─ tests/
   ├─ fixtures/migrations/             # Sample 0001_init.{up,down}.sql (linted by sqlfluff)
   ├─ contracts/                       # L1 JSON Schema validation & schema-drift checks
   ├─ unit/                            # L1 unit, Hypothesis compose properties, moto Cognito
   ├─ cli/                             # L3 golden JSON, 12-code exit matrix, determinism
   └─ integration/                     # L5 Postgres testcontainers for db/migrate
```

### Data Flows

1. **Stage 0 (`onech.aiapps.discover` / `onech aiapps discover`)**:
   - Follows the fallback ladder ([docs/spec.md](../spec.md#L203)):
     `scan` (read-only `AccountScanner` over STS/Bedrock/KMS) →
     `customer_run_scan` (`--from-file <scan.json>`) → `vended_account` /
     `documents` / `questionnaire` (`--from-file <questionnaire.yaml>`).
   - Writes `environment.yaml` with `_source` tags on every discovered fact.
   - **Network invariant ([docs/spec.md](../spec.md#L248)):** VPC, subnet, and
     egress facts are **never** defaulted or assumed; if absent from discovery,
     they remain unset so `compose` emits blocking network leaves.

2. **Stage 1 (`onech.aiapps.compose` / `onech aiapps compose`)**:
   - **Inputs:**
     - `requirements.yaml`: apps/recipes to build, languages, integrations
       (e.g. SAP), optional `repo:` block (`provider`, `url`, `owner`,
       `visibility`, `default_branch`, `connection`, `ci`, `protections`).
     - `environment.yaml`: discovered account/region/IdP/network facts with
       `_source`.
     - `policy.yaml`: `data_residency` (`region_only` | `apac` | `global`, with
       legacy `sg_only` normalized to `region_only` when `region ==
       "ap-southeast-1"`), `sector` (`general` | `bfsi` | `public_sector`,
       default `general`), `geo_allowed` (task names: `["judge", "guardrails"]`),
       `judge_models_allowed`, `models_signed_opt_in`, `models_with_transfer_assessment`.
     - `customer.json`: customer metadata (`customer_id`, `name`,
       `aws_account_id`, `region`, optional `sector` overridden by
       `policy.yaml#sector`).
   - **Resolution precedence:** Profile defaults (`standard` | `budget` |
     `strict`) → `environment.yaml` facts → `requirements.yaml` selections →
     `policy.yaml` constraints (highest precedence). Every overridden field is
     recorded in `_provenance`.
   - **Validation & DAG expansion:**
     - Validates resolved services and model IDs against
       `regions/<region>.json`, checking `data_residency`, `geo_allowed` task
       allowances, `models_signed_opt_in` (blocking Chinese-origin models
       unconditionally for `sector in {"bfsi", "public_sector"}`), and 60-day
       model EOL.
     - Expands the declarative capability catalog into `deps.json`
       (`onech.deps/1`), activating only capabilities required by inputs. Missing
       `repo:` or missing network facts become blocking leaves.
     - Computes `bom.json` (AWS services, locked package versions, model IDs,
       and offline static monthly cost estimate `{low, high, basis}` in USD from
       a versioned price table in `compose`).
   - **Output contract by exit code ([docs/spec.md](../spec.md#L282-L288)):**
     - **Exit `0` (complete):** writes `onech.yaml`, `composition.md`,
       `bom.json`, empty `gaps.yaml`, and `deps.json`.
     - **Exit `11` (`GAPS_FOUND`):** writes `onech.yaml`, `composition.md`,
       `bom.json`, non-empty `gaps.yaml`, and `deps.json`.
     - **Exit `10` (`POLICY_CONFLICT`):** writes **only `composition.md`**
       explaining the conflict (e.g. `repo.visibility: public`, `global.*`
       under `region_only`, Chinese-origin model for BFSI) and **never** writes
       `onech.yaml`.
     - **Exit `64` (`USAGE`):** invalid CLI args or malformed input schema;
       writes no output files.

3. **Runtime (`api` → `auth` → `db`)**:
   - Incoming API Gateway Lambda event enters `onech.aiapps.api.app()`.
   - Middleware extracts or generates `x-request-id`, reads the Bearer JWT, and
     calls `onech.aiapps.auth.JwtVerifier.verify()`.
   - `JwtVerifier` validates signature (RS256/ES256 via cached JWKS with `kid`
     refresh on miss), `iss`, `exp`/`nbf`, rejects `alg: none`, enforces
     `token_use == "access"` (and `client_id` match) for Cognito access tokens,
     maps `role_claim` + `group_claim` via `auth.role_map`, and checks MFA
     claims when `auth.mfa == "required"`.
   - Missing `role_claim` yields empty `Principal.roles`, causing
     `@require_role(...)` to fail closed with HTTP `403` RFC 7807 JSON.
   - Handlers open a DB transaction with `with db.tenant_scope(conn,
     principal.tenant_id): ...`, which rejects `None`/empty `tenant_id` and
     runs `SELECT set_config('app.tenant_id', %s, true)`.

---

## Alternatives Considered

### 1. Hand-Authored JSON Schemas + Bidirectional Tests vs. Automated Pydantic Codegen
- **Option A (Rejected for W1):** Generate Pydantic models from `contracts/v1/`
  using `datamodel-code-generator` (not in locked deps) and ship OpenAPI
  contracts in W1.
  - *Why rejected:* Adds an unpinned codegen dependency in W1, and no REST
    business endpoints exist until W2 (`records`/`export`), so OpenAPI files
    would be empty placeholders.
- **Option B (Chosen for W1):** Author JSON Schemas in `contracts/v1/` as the
  source of truth, hand-author matching frozen Pydantic v2 models in
  `onech.aiapps.config`, and enforce bidirectional L1 contract tests plus a CI
  guard that fails if any schema changes without updating fixtures/version.
  *Trade-off:* Acknowledged pragmatic deviation from
  [docs/spec.md](../spec.md#L31) for W1; OpenAPI contracts and codegen
  evaluation move to W2/Phase 3 (TypeScript).

### 2. In-Lambda JWKS Verification (`PyJWT` + `cryptography`) vs. API Gateway Authorizer Only
- **Option A (Rejected):** Trust pre-validated claims injected by an API
  Gateway Cognito/JWT authorizer without in-Lambda verification.
  - *Why rejected:* Breaks `oidc_direct_api` (Entra direct PKCE) portability,
    cannot enforce `mfa: required` or `token_use == "access"` consistently
    across Cognito/OIDC/M2M in unit tests, and leaves handlers vulnerable if
    invoked directly or misconfigured.
- **Option B (Chosen):** Implement `JwtVerifier` in `onech.aiapps.auth` backed
  by `PyJWT` + `cryptography` behind an injectable `JwksProvider` protocol.

### 3. SQLAlchemy / Alembic vs. Raw `psycopg` 3 + Numbered SQL Migrations
- **Option A (Rejected):** Use SQLAlchemy ORM and Alembic.
  - *Why rejected:* Neither is in [docs/versions.md](../versions.md), ORM
    startup adds Lambda cold-start latency (target: p95 init ≤ 1 s), and Phase
    2/3 `FORCE RLS` + `SET LOCAL` tenant scoping is clearer with explicit
    `psycopg` 3 transactions and `sqlfluff`-linted SQL files.
- **Option B (Chosen):** Thin `psycopg` 3 wrapper + deterministic SQL migration
  and seed runner tracked in `_onech_migrations` with SHA-256 checksums.

### 4. FastAPI + Mangum vs. `aws-lambda-powertools` `APIGatewayRestResolver`
- **Option A (Rejected):** Use FastAPI + Mangum inside Lambda.
  - *Why rejected:* `aws-lambda-powertools==3.41.0` is locked in
    [pyproject.toml](../../pyproject.toml#L10), has lower cold-start overhead,
    provides structured logging/tracing/metrics natively, and is explicitly
    specified in [docs/spec.md](../spec.md#L37).
- **Option B (Chosen):** Wrap `APIGatewayRestResolver` in `onech.aiapps.api`
  with RFC 7807 handlers, `x-request-id`, and `@require_role()`.

### 5. Declarative Capability Catalog + DAG vs. Imperative Compose Branching
- **Option A (Rejected):** Hardcode per-recipe `if/else` branches in `compose`.
  - *Why rejected:* Cannot cleanly power `deps graph --why <leaf>`, incremental
    subtree re-opening, or the orphan check ([docs/spec.md](../spec.md#L356-L366)).
- **Option B (Chosen):** Declarative capability catalog in `onech.aiapps.deps`
  evaluated by a pure, order-independent DAG builder.

---

## Risks & Mitigations

| Risk | Impact | Mitigation |
| --- | --- | --- |
| **Non-deterministic CLI output** (timestamps, dict order, absolute paths) breaks L3 determinism | High — fails Phase 1 must-pass #2 & #3 | Inject a `Clock` callable (fixed in tests), sort all JSON keys and DAG nodes by ID, normalize paths to repo-relative POSIX form, and hash canonical JSON (`sort_keys=True, separators=(",", ":")`). |
| **Licence trap on `psycopg[binary]`** (bundles `libpq`, interacting with LGPL exception in [docs/spec.md](../spec.md#L993)) | High — fails licence gate | Record the LGPL exception in `licences.csv`, run `pip-licenses` in PR CI L0, and verify dynamic linking policy before shipping Lambda layers in W4 (switch Lambda layer build to `psycopg[c]` or system `libpq` if legal review requires strict dynamic linking). |
| **JWT & OIDC security flaws** (ID-token-as-access-token confusion, JWKS `kid` rotation outage, SSRF via `issuer` URL) | High — auth bypass / SSRF | Enforce `token_use == "access"` for Cognito user tokens (`m2m` checks `scope`), refresh JWKS once on unknown `kid` with rate-limited cooldown, and restrict OIDC `issuer` discovery URLs to `https://` with private/link-local IP blocking. |
| **PII / secret leakage** in `OnechError`, RFC 7807 responses, or `discover` output | High — security/compliance | Never include raw tokens, DSNs, or secret values in `OnechError.cause` or `environment.yaml`; run `detect-secrets` in PR CI L0 and assert no secret substrings in L1/L3 error tests. |
| **Config precedence or contract-to-Pydantic drift** across profile defaults, overlays, and `policy.yaml` | Medium — silent misconfiguration | Lock precedence order (`profile < environment < requirements < policy`) with `_provenance` tracking, and run bidirectional contract tests comparing Pydantic output against `contracts/v1/*.schema.json`. |
| **Python 3.14 wheel availability** for pinned packages | Medium — blocks W1 setup | Pin `uv==0.13.9` and Python `3.14.10` in `.python-version` and CI; enforce `uv lock --check` in L0. Document any required pin adjustment in `decisions/`. |

---

## Detailed Implementation Plan

### Target Scope & File Boundary

All paths are repository-relative. Implementers must only create or modify the
files listed below.

**Modified files:**
- `pyproject.toml` — convert to a virtual `uv` workspace root (`[tool.uv.workspace] members = ["packages/aiapps"]`, remove root `[project]`, keep `[dependency-groups]`, `[tool.uv]`, and tool configs for `ruff`, `pyright`, `sqlfluff`, `pytest`).
- `docs/versions.md` — add exact pins for `PyYAML`, `PyJWT`, `cryptography`, and `hatchling` (matching `decisions/0001-w1-dependency-pins.md`).

**Created files:**
- `AGENTS.md` (≤ 8 KB)
- `licences.csv`
- `uv.lock`
- `.github/workflows/ci.yml`
- `decisions/README.md`
- `decisions/0001-w1-dependency-pins.md`
- `regions/ap-southeast-1.json`
- `contracts/v1/onech.schema.json`
- `contracts/v1/requirements.schema.json`
- `contracts/v1/environment.schema.json`
- `contracts/v1/policy.schema.json`
- `contracts/v1/customer.schema.json`
- `contracts/v1/deps.schema.json`
- `contracts/v1/bom.schema.json`
- `contracts/v1/gaps.schema.json`
- `contracts/v1/cli-envelope.schema.json`
- `contracts/v1/error.schema.json`
- `packages/aiapps/pyproject.toml`
- `packages/aiapps/src/onech/aiapps/__init__.py`
- `packages/aiapps/src/onech/aiapps/py.typed`
- `packages/aiapps/src/onech/aiapps/errors.py`
- `packages/aiapps/src/onech/aiapps/config/__init__.py`
- `packages/aiapps/src/onech/aiapps/config/models.py`
- `packages/aiapps/src/onech/aiapps/config/profiles.py`
- `packages/aiapps/src/onech/aiapps/config/region.py`
- `packages/aiapps/src/onech/aiapps/config/loader.py`
- `packages/aiapps/src/onech/aiapps/db/__init__.py`
- `packages/aiapps/src/onech/aiapps/db/connection.py`
- `packages/aiapps/src/onech/aiapps/db/migrations.py`
- `packages/aiapps/src/onech/aiapps/auth/__init__.py`
- `packages/aiapps/src/onech/aiapps/auth/principal.py`
- `packages/aiapps/src/onech/aiapps/auth/jwt_verifier.py`
- `packages/aiapps/src/onech/aiapps/auth/cognito.py`
- `packages/aiapps/src/onech/aiapps/api/__init__.py`
- `packages/aiapps/src/onech/aiapps/api/problem.py`
- `packages/aiapps/src/onech/aiapps/api/pagination.py`
- `packages/aiapps/src/onech/aiapps/api/resolver.py`
- `packages/aiapps/src/onech/aiapps/discover/__init__.py`
- `packages/aiapps/src/onech/aiapps/discover/scanner.py`
- `packages/aiapps/src/onech/aiapps/deps/__init__.py`
- `packages/aiapps/src/onech/aiapps/deps/catalog.py`
- `packages/aiapps/src/onech/aiapps/deps/graph.py`
- `packages/aiapps/src/onech/aiapps/compose/__init__.py`
- `packages/aiapps/src/onech/aiapps/compose/engine.py`
- `packages/aiapps/src/onech/aiapps/compose/pricing.py`
- `packages/aiapps/src/onech/aiapps/validate/__init__.py`
- `packages/aiapps/src/onech/aiapps/validate/checker.py`
- `packages/aiapps/src/onech/aiapps/cli/__init__.py`
- `packages/aiapps/src/onech/aiapps/cli/main.py`
- `packages/aiapps/src/onech/aiapps/cli/output.py`
- `tests/conftest.py`
- `tests/fixtures/migrations/0001_init.up.sql`
- `tests/fixtures/migrations/0001_init.down.sql`
- `tests/fixtures/migrations/0001_init.seed.sql`
- `tests/contracts/test_schemas.py`
- `tests/unit/test_errors.py`
- `tests/unit/test_config_and_region.py`
- `tests/unit/test_compose_properties.py`
- `tests/unit/test_auth.py`
- `tests/unit/test_api.py`
- `tests/cli/test_cli_exit_codes.py`
- `tests/cli/test_cli_compose_determinism.py`
- `tests/cli/test_cli_deps_and_validate.py`
- `tests/integration/test_db_postgres.py`

*(Note: `.python-version` already exists at repo root pinned to `3.14.10`; do
not create `packages/aiapps/src/onech/__init__.py` so `onech` remains a PEP 420
namespace package.)*

---

### Incremental Build Phases & Checkpoints

#### Phase 1A: Workspace, Dependency Pins, Contracts, Region Snapshot, and Errors
1. **Workspace & pinned build backend:**
   - Record `decisions/0001-w1-dependency-pins.md` (status: `taken`) approving
     exact pins for `PyYAML`, `PyJWT`, `cryptography`, and `hatchling`, and add
     those exact pins to `docs/versions.md`.
   - Convert root `pyproject.toml` into a virtual workspace root:
     - Remove `[project]` from root `pyproject.toml`.
     - Add `[tool.uv.workspace] members = ["packages/aiapps"]` and
       `[tool.uv] package = false`.
     - Keep `[dependency-groups]` (`cdk`, `cli`, `test`, `evals`, `redteam`,
       `quality`) and add `[tool.ruff]`, `[tool.pyright]` (`typeCheckingMode =
       "strict"` for `packages/aiapps/src`), and `[tool.sqlfluff.core]`
       (`dialect = "postgres"`).
   - Create `packages/aiapps/pyproject.toml`:
     - `[build-system]` using pinned `hatchling==<pin>` with
       `[tool.hatch.build.targets.wheel] packages = ["src/onech"]`.
     - `[project] name = "onech-aiapps"`, `version = "0.0.0"`,
       `requires-python = "==3.14.*"`, runtime `dependencies` copied from root
       plus pinned `PyYAML`, `PyJWT`, `cryptography`, and `[project.scripts]`
       `onech = "onech.aiapps.cli.main:entry_point"`.
   - Create `licences.csv` listing allowed licences (`MIT`, `Apache-2.0`,
     `BSD-2-Clause`, `BSD-3-Clause`, `ISC`, `MIT-0`, `MPL-2.0`, `HPND`) and the
     explicit LGPL-3.0 exception for `psycopg` / `psycopg-binary`.
   - Run `uv lock` to generate `uv.lock`.
   - Create `AGENTS.md` (≤ 8 KB) and `decisions/README.md`.
2. **Contracts (`contracts/v1/*.schema.json`):**
   - Author Draft 2020-12 JSON Schemas with `"additionalProperties": false`:
     - `onech.schema.json`: `version` (`const: 1`), `customer`, `aiapps`
       (`profile`, `hardened`, `region`, `tenancy`, `llm`, `auth`, `db`,
       `storage`, `knowledge`, `guardrails`, `docai`, `hitl`, `jobs`, `sap`,
       `evals`, `network`, `observability`, `apps`, `environments`), optional
       `_provenance`.
     - `requirements.schema.json`: `apps[]`, `languages[]`, optional
       `integrations` (e.g. `sap`), optional `repo` (`provider`, `url`,
       `owner`, `visibility` enum `private | public`, `default_branch`,
       `connection`, `ci`, `protections`) — **`repo` is optional** in schema so
       missing `repo` triggers exit `11` (`GAPS_FOUND`), not exit `64`.
     - `environment.schema.json`: `region`, `aws_account_id`, optional
       `identity`, optional `network` (never defaulted), `_source` tags.
     - `policy.schema.json`: `data_residency` (`region_only | sg_only | apac |
       global`), `sector` (`general | bfsi | public_sector`), `geo_allowed`
       (array of enum `"judge" | "guardrails"`), `judge_models_allowed` (array
       of model IDs), `models_signed_opt_in` (array of model IDs),
       `models_with_transfer_assessment` (array of model IDs).
     - `customer.schema.json`: `customer_id`, `name`, `aws_account_id`,
       `region`, optional `sector`.
     - `deps.schema.json`: `schema: "onech.deps/1"`, `nodes[]`, `edges[]`,
       `leaves[]` (`id`, `kind`, `owner`, `role`, `status`, `evidence`,
       `source`, `blocking`, `tags[]`, `due_date`, `activated_by[]`, optional
       `waiver`).
     - `bom.schema.json`: `schema_version`, `region`, `profile`, `services[]`,
       `packages[]`, `models[]`, `monthly_cost_estimate_usd: {low, high, basis}`.
     - `gaps.schema.json`: `schema_version`, `blocking_count`, `gaps[]`
       (`leaf_id`, `kind`, `owner`, `role`, `reason`, `remediation`, `due_date`).
     - `cli-envelope.schema.json` (`schema_version`, `command`, `ok`,
       `exit_code`, `content_hash`, `data`, `error`) and `error.schema.json`
       (`code`, `exit_code`, `http_status`, `cause`, `valid_values`,
       `remediation`, `doc_path`).
3. **Region snapshot (`regions/ap-southeast-1.json`):**
   - Encode exact model keys matching [docs/spec.md](../spec.md#L139-L151):
     - `anthropic.claude-sonnet-5` (`route: "in_region"`, `origin: "us"`)
     - `global.anthropic.claude-sonnet-5` (`route: "global"`, `origin: "us"`)
     - `global.anthropic.claude-haiku-5-5` (`route: "global"`, `origin: "us"`)
     - `apac.amazon.nova-pro-v1:0` (`route: "geo_apac"`, `origin: "us"`)
     - `apac.amazon.nova-lite-v1:0` (`route: "geo_apac"`, `origin: "us"`)
     - `global.amazon.nova-2-lite-v1:0` (`route: "global"`, `origin: "us"`)
     - `cohere.embed-multilingual-v3` (`route: "in_region"`, `origin: "ca"`)
     - `global.cohere.embed-v4` (`route: "global"`, `origin: "ca"`)
     - `moonshotai.kimi-k2.5` (`route: "in_region"`, `origin: "cn"`,
       `opt_in_required: true`)
     - `global.data-automation-v1` (`route: "global"`, `origin: "us"`)
     - Guardrails: `apac.guardrail.v1:0` (`route: "geo_apac"`).
     - Each entry carries `eol_date: str | null`.
4. **Structured errors (`errors.py`):**
   - `ExitCode(IntEnum)` with all 12 spec codes (`0, 3, 4, 5, 6, 10, 11, 12,
     13, 14, 15, 64`).
   - `OnechError(Exception)` with `code`, `exit_code`, `http_status` (default
     derived from `ExitCode` via deterministic table: `3->404`, `4->401` with
     explicit `403` for RBAC/forbidden, `5->503`, `6->503`, `10->409`,
     `11->422`, `12->403`, `13->403`, `14->409`, `15->409`, `64->400`),
     `cause`, `valid_values`, `remediation`, `doc_path`, and `.to_dict()`.

**Checkpoint 1A:** `uv sync --group test --group quality --group cli` succeeds;
`ruff check`, `pyright`, `detect-secrets`, `pip-licenses`, and
`pytest tests/contracts tests/unit/test_errors.py` pass.

---

#### Phase 1B: `onech.aiapps.config` & Region/Residency Validator
1. **`config/models.py`:**
   - Frozen Pydantic v2 models (`ConfigDict(extra="forbid", frozen=True)`)
     mirroring `contracts/v1/` schemas.
   - Define `Money(minor: int, currency: str)` here and re-export from
     `onech.aiapps.config`.
2. **`config/profiles.py`:**
   - Profile defaults for `standard`, `budget`, `strict`.
   - Reject `hardened: true` unless `profile == "strict"` (`POLICY_CONFLICT`,
     exit `10`).
3. **`config/region.py`:**
   - Normalize `data_residency == "sg_only"` → `"region_only"` (if `region ==
     "ap-southeast-1"`, else `POLICY_CONFLICT` exit `10`).
   - Validate all models and guardrails against `regions/<region>.json`:
     - Under `region_only`: reject any `route == "global"` model (`exit 10`);
       reject `route == "geo_apac"` unless the model's task (`judge` or
       `guardrails`) is listed in `policy.geo_allowed` (and for `judge`, model
       ID is in `policy.judge_models_allowed`).
     - Reject `origin == "cn"` unless listed in `policy.models_signed_opt_in`;
       unconditionally reject when `sector in {"bfsi", "public_sector"}`
       (`exit 10`).
     - Reject any model whose `eol_date` is within 60 days of injected
       `clock()` (`POLICY_CONFLICT`, exit `10`).
4. **`config/loader.py`:**
   - `load(path, env=None, region_dir=..., policy=..., clock=...) ->
     OnechConfig` using `yaml.safe_load`, deep-merging `environments.<env>`,
     validating via Pydantic + `region.py`.

**Checkpoint 1B:** `pytest tests/unit/test_config_and_region.py` passes.

---

#### Phase 1C: Core Runtime (`db`, `auth`, `api`)
1. **`db/connection.py` & `db/migrations.py`:**
   - `connect(dsn=None, *, autocommit=False, allow_insecure_local=False)` using
     `psycopg.connect`, defaulting to `sslmode=require`.
   - `tenant_scope(conn: psycopg.Connection, tenant_id: str)`: validates
     non-empty `tenant_id`, runs `SELECT set_config('app.tenant_id', %s, true)`
     inside a transaction.
   - `migrate(conn, migrations_dir, *, direction="up", target=None,
     apply_seeds=False)`: discovers paired `NNNN_<slug>.up.sql` / `.down.sql`
     (and optional `.seed.sql`), verifies SHA-256 checksums in
     `_onech_migrations`, executes each step atomically.
   - Add `tests/fixtures/migrations/0001_init.{up,down,seed}.sql` so both L0
     `sqlfluff lint` and L5 integration tests run against real SQL.
2. **`auth/principal.py`, `auth/jwt_verifier.py`, `auth/cognito.py`:**
   - `Principal(user_id, roles, groups, auth_source, tenant_id="default",
     email=None)` where `auth_source` is `cognito_native | cognito_federated |
     oidc_direct_api | m2m`.
   - `JwtVerifier`: uses `PyJWT` + `cryptography` with injectable
     `JwksProvider`; enforces `https://` issuer (blocking private/loopback IPs
     against SSRF), RS256/ES256 only (rejects `alg: none`), `exp`/`nbf`,
     single JWKS cache refresh on unknown `kid`, Cognito `token_use == "access"`
     + `client_id` check (rejecting ID tokens used as access tokens), `m2m`
     client-credentials scope extraction, `role_map` mapping of `role_claim` +
     `group_claim`, and MFA claim verification when `auth.mfa == "required"`.
   - `CognitoAdmin` (`list_users`, `invite`, `set_groups`, `disable`) over
     injectable `boto3` `cognito-idp` client.
3. **`api/problem.py`, `api/pagination.py`, `api/resolver.py`:**
   - `problem_response(...)` returning RFC 7807 `application/problem+json` with
     `x-request-id` and `code`.
   - `paginate(items, *, limit=50, cursor=None)` with base64url cursor and max
     limit `200`.
   - `app(config, verifier=None)` wrapping `APIGatewayRestResolver` with
     `current_user()`, `@require_role(*roles)` (`403` RFC 7807 on missing/unmatched
     role), `401` RFC 7807 on auth failure, and `OnechError` → RFC 7807 handler
     using `error.http_status`.

**Checkpoint 1C:** `pytest tests/unit/test_auth.py tests/unit/test_api.py` and
`pytest tests/integration/test_db_postgres.py` pass.

---

#### Phase 1D: Core Library (`discover`, `deps`, `compose`, `validate`), Thin CLI & PR CI
1. **`discover/scanner.py`:**
   - `AccountScanner` protocol + `discover_environment(scanner=None,
     from_file=None, clock=...) -> EnvironmentConfig`. Never assumes VPC,
     subnets, or egress.
2. **`deps/catalog.py` & `deps/graph.py`:**
   - Declarative Phase 1 capability catalog (`core.db`, `core.api`, `core.auth`,
     `core.storage`, `core.llm`, `core.docai`, `core.hitl`, `core.jobs`,
     `core.sap`, `core.evals`, `core.repo`, `core.network`).
   - `build_deps_graph(...)`, `find_orphans(onech_config, deps_graph)`,
     `waive_leaf(graph, leaf_id, by, reason, now)` (refusing waivers on leaves
     tagged `residency`, `security`, or `hardened` with exit `10`), and
     `why_leaf(graph, leaf_id)`.
3. **`compose/engine.py` & `compose/pricing.py`:**
   - Implements full Stage 1 resolution and exact exit-code file-write contract
     (`0` / `11` write all 5 artifacts; `10` writes **only `composition.md`**;
     `64` writes nothing).
   - Static offline pricing table in `compose/pricing.py` for `bom.json`.
   - Enforces exit `12` (`REFUSED_CONTEXT`) if invoked inside a Lambda/ECS
     runtime (`AWS_EXECUTION_ENV` set) or when target output directory has
     uncommitted dirty config unless `--force` is passed.
4. **`validate/checker.py`:**
   - Validates `onech.yaml` against `contracts/v1/onech.schema.json`, runs
     region/residency/EOL checks, checks `AGENTS.md` ≤ 8192 bytes if present,
     and runs `find_orphans` if `deps.json` is provided.
5. **`cli/output.py` & `cli/main.py`:**
   - Thin Typer shell exposing `onech aiapps`:
     - Global options: `--output json|text` (auto-defaults to `json` when not
       a TTY) and `--dry-run` on mutating commands (`discover`, `compose`,
       `deps waive`).
     - `discover [--from-file <path>] [--out <path>]`
     - `compose --inputs <dir> --out <dir>`
     - `deps status|next|graph|waive [--deps <path>]` (default `deps.json`;
       `graph` supports `--format mermaid|json` and `--why <leaf>`; `waive`
       takes `<leaf> --by <name> --reason <text>`)
     - `validate [--config onech.yaml] [--deps deps.json]`
     - `schema <name>` and `describe`
   - Never prompts when stdin is not a TTY; logs only to `stderr`; emits
     canonical JSON matching `cli-envelope.schema.json` with `content_hash`.
6. **PR CI (`.github/workflows/ci.yml`):**
   - Python `3.14.10`, `uv==0.13.9`, zero AWS credentials:
     - L0: `uv lock --check`, `ruff check`, `ruff format --check`, `pyright`,
       `sqlfluff lint tests/fixtures/migrations`, `detect-secrets scan`,
       `pip-licenses` check against `licences.csv`, `AGENTS.md` ≤ 8192 bytes.
     - L1 + L3: `pytest tests/contracts tests/unit tests/cli -n auto`.
     - L5: `pytest tests/integration` (Postgres testcontainers).

**Checkpoint 1D:** Full PR CI workflow passes locally and in GitHub Actions in
under 5 minutes with zero AWS credentials.

---

### Test Plan

| Layer | File | Specific Test Cases (Happy Path & Edge Cases) |
| --- | --- | --- |
| L1 Contracts | `tests/contracts/test_schemas.py` | Every JSON Schema in `contracts/v1/` is valid Draft 2020-12; sample fixtures for all 10 schemas validate cleanly; unknown extra keys fail validation; Pydantic model serialization matches `contracts/v1/`. |
| L1 Errors | `tests/unit/test_errors.py` | All 12 `ExitCode` values map to expected default `http_status`; `OnechError.to_dict()` validates against `error.schema.json` and never leaks sensitive fields. |
| L1 Config & Region | `tests/unit/test_config_and_region.py` | Standard/budget/strict defaults; `hardened: true` rejected on standard/budget (exit 10); `region_only` and legacy `sg_only` reject `global.*` (exit 10); strict rejects Nova Pro / Standard Guardrails unless `geo_allowed` contains `judge` / `guardrails`; Chinese-origin model rejected without `models_signed_opt_in` and always rejected for `sector: bfsi` / `public_sector`; EOL within 60 days fails; `environments.dev` overlay merges cleanly. |
| L1 Compose Properties | `tests/unit/test_compose_properties.py` | Hypothesis property tests: valid input produces valid `onech.yaml` and `deps.json`; `compose` is idempotent and order-independent; invalid input exits `64` or `10` without crashing; no SAP requirement yields zero SAP nodes/leaves; orphan check fails on injected `sap:`; waiving `residency`/`security` leaf exits `10`; exit `10` writes only `composition.md` (no `onech.yaml`); exit `11` writes `onech.yaml` + non-empty `gaps.yaml`. |
| L1 Auth | `tests/unit/test_auth.py` | Valid Cognito native, Cognito federated, Entra direct (`oidc_direct_api`), and `m2m` JWTs resolve to `Principal` with mapped roles/groups; ID token rejected as access token (`token_use`); expired/wrong `iss`/`aud`/`client_id`/bad sig/`alg: none` fail with `401`; unknown `kid` triggers single JWKS refresh; non-HTTPS or private-IP `issuer` rejected; missing `role_claim` yields empty roles; `mfa: required` rejects missing MFA claim; `moto` tests for `list_users`, `invite`, `set_groups`, `disable`. |
| L1 API | `tests/unit/test_api.py` | Authorized request echoes `x-request-id`; missing role returns `403` RFC 7807; invalid token returns `401` RFC 7807; `OnechError` maps via `http_status` to RFC 7807 without stack trace; `paginate()` covers empty list, cursor traversal, invalid cursor (`400`), and limit cap (`200`). |
| L3 CLI Exit Matrix | `tests/cli/test_cli_exit_codes.py` | Exercises all 12 exit codes (`0, 64, 10, 11, 3, 4, 5, 6, 12, 13, 14, 15`) with `--output json` validated against `cli-envelope.schema.json`: live W1 commands cover `0, 3, 4, 10, 11, 12, 64`; deferred codes (`5, 6, 13, 14, 15`) are exercised via a test-only `CliRunner` command fixture wired to the shared CLI error handler. |
| L3 CLI Determinism | `tests/cli/test_cli_compose_determinism.py` | Running `compose` twice with fixed clock produces byte-identical outputs and `content_hash`; `visibility: public` exits `10` (writing only `composition.md`); missing `repo:` exits `11`; `--dry-run` writes zero files. |
| L3 CLI Commands | `tests/cli/test_cli_deps_and_validate.py` | `discover --from-file ... --out ...` (never assumes network facts); `deps status/next/graph/waive --deps ...`; `validate` fails on `AGENTS.md` > 8 KB or orphan section; `schema` and `describe` emit valid JSON. |
| L5 Integration | `tests/integration/test_db_postgres.py` | Postgres testcontainer: `migrate(up, apply_seeds=True)` applies `0001_init.{up,seed}.sql` and records checksum; re-run is a no-op; checksum drift raises `OnechError`; `migrate(down)` rolls back cleanly; `tenant_scope(conn, tenant_id)` sets `app.tenant_id` locally and rejects empty/None `tenant_id`. |
