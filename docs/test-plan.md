# Test plan

This is the test plan for `onech-aiapps`. It maps the spec's test layers to the pinned frameworks in [versions.md](versions.md), the phase that first needs each one, and the Phase 1 must-pass bar. The full testing rules, quality gates, development loop, UX/DX, and security controls live in [spec.md#testing](spec.md#testing) (single source of truth; not duplicated here).

## Principle

Pull requests run fast and deterministic: no AWS credentials and no Bedrock calls (total PR budget < 15 min). Real AWS, real models and real users are tested nightly, at release and at go-live.

## Verification and proof strategy

Every capability in `onech-aiapps` belongs to one of three proof classes so PR pipelines stay fast and deterministic while AI outcomes remain statistically rigorous:

| Proof class | Scope | How we prove correctness & edge cases |
| --- | --- | --- |
| **A · Kernel invariants** *(zero tolerance)* | `compose`, `deps.json`, `db.tenant_scope`, `llm` residency/budget/pricing resolver, `Solution` CDK orphan & stateful guards, minor-unit money codec | Hypothesis property tests (idempotency, order-independence), L1 `compose` edge-case matrix, real Postgres (`testcontainers`) adversarial `FORCE RLS` + `SET LOCAL` tests, CDK template assertions (`exit 15` on stateful replacement), and weekly `mutmut` mutation testing to prove tests catch real bugs rather than testing mocks |
| **B · Boundary & integration** *(seam-mocked on PR, real sandbox nightly)* | `api`/`auth`, `storage`, `jobs`, `sap`, `databricks`, `docai` preprocess, Copier recipes, `copier update`, `onech aiapps eject` | Single `contracts/` JSON Schema & OpenAPI suite run against both Python and TS runtimes; `schemathesis` API fuzzing + negative JWT authz suite; `moto` / `botocore.Stubber` / Step Functions `TestState` / recorded Bedrock Converse, SAP OData & Databricks fixtures; `pytest-copie` end-to-end recipe generation + `copier update` + `eject` dry-run proving zero 1CloudHub registry/endpoint dependencies; nightly seeded-fault **negative preflight** proving alarms actually fire |
| **C · Probabilistic AI outcomes** *(statistical proof, never string equality)* | OCR/extraction accuracy, RAG grounding, SQL execution accuracy, SEA PII recall, guardrails, red-teaming | Repeated trials (`K ≥ 3`), Wilson 95% CI lower bounds, paired bootstrap 95% CIs + Holm/Benjamini–Hochberg correction across variants, cross-family calibrated judges (`TPR/TNR ≥ 0.85, kappa ≥ 0.6`), blind held-out sets, and `garak`/`PyRIT` prompt-injection & canary-leak suites |

## Layers, frameworks and phases

| Layer | Frameworks (pinned) | Runs | Budget | Phase |
| --- | --- | --- | --- | --- |
| L0 Static | ruff 0.17.6, pyright 1.1.414, sqlfluff 4.5.0, cfn-lint 1.61.0; eslint 10.15.0, tsc 6.0.3, biome 2.6.8 | pre-commit, PR | < 1 min | 1 (TS/UI for static Blueprint; jsii: 3) |
| L1 Unit and contract | pytest 9.2.0, pytest-cov 7.1.0, pytest-xdist 3.8.0, hypothesis 6.170.17, moto 5.2.5, syrupy 7.0.3, jsonschema 4.26.0, botocore Stubber, recorded Converse fixtures; vitest 5.1.1 | PR | < 3 min, ~70% of tests | 1 (vitest for Blueprint; TS runtime: 3) |
| L2 CDK | aws-cdk-lib 2.278.0 `assertions` (Python in Phase 1; TS/vitest + jsii smoke test in Phase 3), cdk-nag 3.1.0 via `Annotations`, cfn-guard 3.3.0 on `cdk.out`, checkov 3.4.6; stateful logical-ID stability diff | PR | < 3 min | 1 (TS/jsii: 3) |
| L3 CLI | pytest golden JSON, full exit-code matrix (`0, 1, 3, 4, 5, 6, 7, 10, 11, 12, 13, 14, 15, 64, 130`), schema check on every `--output json`, stdout/stderr purity, `< 100 ms` `--help` startup, run-twice byte-identical | PR | < 2 min | 1 |
| L4 Workflow and agent | Step Functions `TestState` API (bounded `Workflow` DAG, ASL cycle check, `StepEnvelope` circuit breakers); strands-agents 1.65.0 with stub model and ToolSimulator; `agentcore dev` (bedrock-agentcore-starter-toolkit 0.3.14) | PR mocked, nightly real | < 5 min PR | 1 (`jobs`, `hitl`); 2 (`agents`) |
| L5a Integration and API | testcontainers 4.15.0 (Postgres Alembic `upgrade -> downgrade -> upgrade`), schemathesis 4.33.4 against OpenAPI contracts, mock SAP OData fault injection | PR (parallel L5a + L5b), nightly | < 8 min | 1 |
| L5b Recipes & Eject | pytest-copie 0.3.1 generates `doc-ai-erp` → `uv sync`, `cdk synth`, generated tests; `copier update` incl. `onech:owned-by-customer` conflict test; `onech aiapps eject --dry-run` | PR (parallel L5a + L5b), nightly (full matrix) | < 8 min (< 12 min PR wall-clock) | 1 |
| L6 Deployed (nightly) | 3 parallel leased sandbox accounts in ap-southeast-1 (`standard`, `budget`, `strict`); preflight (incl. negative fault injection) + `eject --dry-run` + SnapStart `python3.14` check; tenant isolation suite | nightly | < 30 min parallel deploy (≤ 45 min total incl. teardown) | 1 |
| L7 Quality and go-live | Golden sets with 95% Wilson CI lower bound (`K >= 3`; strands-agents-evals 1.11.0, deepeval 4.3.4, ragas 0.4.4, inspect-ai 0.3.291); judge calibration (TPR/TNR ≥ 0.85, kappa ≥ 0.6) | nightly, release, go-live | per deal | 1 |
| Performance | k6 v2.4.0 (API), locust 2.47.0 (Python load), Bedrock token and cost budgets | release, go-live | — | 1 |
| UX and accessibility | @playwright/test 1.65.1, @axe-core/playwright 4.14.0 | PR/nightly (static Blueprint); nightly (chat/Desk) | < 3 min PR (Blueprint) | 1 (static Blueprint), 2 (chat UIs), 3 (UI packages) |
| Security and red team | garak 0.17.1, pyrit 1.2.1, promptfoo 0.126.0 (nightly/release only); gitleaks v8.30.1, detect-secrets 1.5.0, bandit 1.9.4, pip-audit 2.10.1, trivy v0.76.2, osv-scanner v2.7.1, checkov; Bedrock Guardrails tier per profile | PR (secrets/SAST/deps), nightly/release (garak/PyRIT) | — | 1 (redteam LLM: 2) |
| Supply chain and licences | cyclonedx-bom 9.0.0, @cyclonedx/cyclonedx-npm 7.0.1, pip-licenses 5.5.5, license-checker-rseidelsohn 5.0.1, cosign v3.1.6 | release | — | 1 |

## Phase 1 must-pass list

Phase 1 is done when these pass on the ported Doc-AI repo:

1. **`onech aiapps gate --mode pr` (L0–L5b + static Blueprint TS/axe-core) green on every PR** within the 12-minute target (< 15-minute ceiling), with zero AWS credentials and zero Bedrock calls in CI (L4 `TestState` for `jobs`/`hitl`, L5a `testcontainers` Postgres Alembic `upgrade -> downgrade -> upgrade` + `schemathesis`, L5b `doc-ai-erp` `pytest-copie` + `eject --dry-run`).
2. **CLI contract & exit-code matrix**: all exit codes (`0, 1, 3, 4, 5, 6, 7, 10, 11, 12, 13, 14, 15, 64, 130`) covered with negative fixtures; every `--output json` validates against its schema with zero stdout log/warning leakage; `< 100 ms` `--help` startup; closed stdin / `SIGPIPE` clean; run-twice byte-identical.
3. **Dependency tree, scope refusal & boundedness**: `compose` is deterministic (Hypothesis) and passes the 14-case edge-case matrix; DAG diamond-pruning preserves shared leaves; cycle detection, open-ended/ill-defined requirements, and overlapping S3 trigger prefixes exit `10` with custom-agent-harness remediation; orphan check fails on undeclared resources/extras while honoring declared `escape_hatches:`; a project with no SAP input synthesizes zero SAP resources.
4. **CDK & stateful safety**: `cdk-nag` and `cfn-guard` clean (or each suppression documented); logical-ID stability diff enforces exit `15` on stateful resource replace/delete without `--allow-replace`.
5. **Region, Bedrock-only, residency & overlay invariants**: non-Bedrock model IDs fail validation/`compose`; `data_residency: region_only` refuses any `global.*` model ID and any geo profile outside `policy.yaml` `geo_allowed` at both compose/synth time **and** runtime (`llm.model_for()` / `llm.converse()`); `environments:` overlays deep-merge and cannot weaken `policy.yaml` invariants; YAML leading-zero account IDs preserved as strings.
6. **Strict profile**: judge runs on Nova Pro (APAC geo) only when `geo_allowed: [judge, guardrails]`; otherwise the in-region Claude judge, with calibration recorded.
7. **Doc-AI, ASEAN currencies & SAP resilience**: per-language Doc-AI and PII cases for EN, TH, VI, MS, ID, and TL (Textract for supported languages, `vision_llm` otherwise; deterministic log scrubber + async LLM PII recogniser catch seeded PII in all six); ASEAN minor-unit currency codec tests (`IDR`/`VND` 0-decimal vs `SGD`/`MYR`/`PHP`/`THB` 2-decimal); `docai.preprocess` rejects ZIP-slip, zip bombs, and corrupt PDFs; SAP mock OData fault-injection tests post-commit timeout idempotency, CSRF/session expiry, and 429/503 backoff.
8. **Pipeline circuit breakers**: `StepEnvelope` S3 claim-check handoff, `max_steps`, `max_cost_usd`, `max_wall_seconds`, `hop_count`, and `LoopDetectedError` verified in L1/L4; S3 `onech:generated=true` anti-recursion verified.
9. **Golden set & Excel**: `doc-ai-erp` golden set passes on the 95% Wilson CI lower bound; template Excel output matches its fixture.
10. **Nightly deploy & supply chain**: 3-stack parallel fresh-account deploy (`standard`, `budget`, `strict`) in under 30 minutes (`≤ 45 min` total incl. negative preflight, `onech aiapps eject --dry-run`, SnapStart `python3.14` check, and teardown); `gitleaks`, `detect-secrets`, SAST/SCA, and licence gate clean (`licences.csv`); SBOMs produced.

### Compose edge-case matrix (L1)

Tested on every PR in L1 (unit + Hypothesis property tests) alongside weekly `mutmut` mutation runs:

| Category | Edge case | Expected behaviour |
| --- | --- | --- |
| Policy conflict | `hardened: true` on `standard` or `budget` profile, or with `network.egress: nat` | Exit `10`; no `onech.yaml` written; conflict recorded in `composition.md` |
| Policy conflict | BFSI or public-sector tenant requesting a Chinese-origin model (even in `models_signed_opt_in`) or `global.*` inference | Exit `10`; no `onech.yaml` written |
| Policy conflict | Non-Bedrock model ID (e.g., `gpt-4o`, `gemini-*`) | Exit `10` or `64`; rejected by Bedrock-only validation |
| Policy conflict | `aiapps.region` lacking an activated service or Bedrock model in `regions/<region>.json`, or `data_residency: region_only` with cross-region/unlisted endpoint | Exit `10`; no `onech.yaml` written |
| Policy conflict | `repo.visibility: public`, POC tier targeting `prod`, or `third_party_packages: deny` without vendored/generated mode | Exit `10`; no `onech.yaml` written |
| Gaps & waivers | Missing network facts (`vpc_id`, `private_subnets`, `egress`) or missing `repo:` block when customer denies scan | Never falls back to `assumed_strict`; exit `11` with blocking leaf in `gaps.yaml` |
| Gaps & waivers | `deps waive` attempted on a residency, security or hardened leaf | Waiver rejected |
| Gaps & waivers | `strict` with `geo_allowed: []` and ASEAN languages (`th`, `id`, `ms`, `tl`) | Falls back to Classic-tier Guardrails (EN/FR/ES), documents ASEAN guardrail gap and same-family judge risk in `composition.md` |
| Multi-app & DAG | Mixed sensitivity in one repo (`website-chatbot` + PII/finance `doc-ai-erp`) | `sensitive: in_region` enforced for the finance/PII app without leaking global inference |
| Multi-app & DAG | Dropping a requirement (e.g., removing `sap_s4` or `voice`) | Prunes entire subtree from `deps.json`, extras, secrets and egress (orphan check passes); flags stateful store deletion for human approval |
| Multi-app & DAG | Editing one requirement after `deps.json` reached 100% verified | Re-opens only the affected subtree (`exit 11`) without clearing unrelated verified leaves |
| Multi-app & DAG | Shuffling `use_cases`, `languages` or `sources.yaml` order; running `compose` twice (Hypothesis) | Identical `onech.yaml` and `deps.json` content hashes; idempotent |
| ASEAN & hygiene | Latin-script ASEAN language (`ms`, `id`, `tl`, `vi`) with `docai.engine: textract` | Routes/overrides to Bedrock `vision_llm` |
| ASEAN & hygiene | Inline secret value (instead of `secret://` or ARN), unknown/typo YAML key, or dirty git config tree on release/CI commands | Rejected before writing outputs (`exit 64` for schema/typo with suggestion; `exit 12` for dirty tree) |

For detailed test rules (executed test-case count + coverage + CODEOWNERS instead of raw assertion count), performance budgets, eval methodology, UX/DX, and security controls, see [spec.md#testing](spec.md#testing).
