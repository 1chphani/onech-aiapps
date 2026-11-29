# Test plan

This is the test plan for `onech-aiapps`. It maps the spec's test layers to the pinned frameworks in [versions.md](versions.md), the phase that first needs each one, and the Phase 1 must-pass bar. The full testing rules, quality gates, development loop, UX/DX, and security controls live in [spec.md#testing](spec.md#testing) (single source of truth; not duplicated here).

## Principle

Pull requests run fast and deterministic: no AWS credentials and no Bedrock calls (total PR budget < 15 min). Real AWS, real models and real users are tested nightly, at release and at go-live.

## Layers, frameworks and phases

| Layer | Frameworks (pinned) | Runs | Budget | Phase |
| --- | --- | --- | --- | --- |
| L0 Static | ruff 0.17.6, pyright 1.1.414, sqlfluff 4.5.0, cfn-lint 1.61.0; eslint 10.15.0, tsc 6.0.3, biome 2.6.8 (TS packages only) | pre-commit, PR | < 1 min | 1 (TS tools: 3) |
| L1 Unit and contract | pytest 9.2.0, pytest-cov 7.1.0, pytest-xdist 3.8.0, hypothesis 6.170.17, moto 5.2.5, syrupy 7.0.3, jsonschema 4.26.0, botocore Stubber, recorded Converse fixtures; vitest 5.1.1 for the TS runtime | PR | < 3 min, ~70% of tests | 1 (vitest: 3) |
| L2 CDK | aws-cdk-lib 2.278.0 `assertions` (Python in Phase 1; TS/vitest + jsii smoke test in Phase 3), cdk-nag 3.1.0 via `Annotations`, cfn-guard 3.3.0 on `cdk.out`, checkov 3.4.6; stateful logical-ID stability diff | PR | < 3 min | 1 (TS/jsii: 3) |
| L3 CLI | pytest golden JSON, full exit-code matrix (`0, 1, 3, 4, 5, 6, 7, 10, 11, 12, 13, 14, 15, 64, 130`), schema check on every `--output json`, stdout/stderr purity, `< 100 ms` `--help` startup, run-twice byte-identical | PR | < 2 min | 1 |
| L4 Workflow and agent | Step Functions `TestState` API (bounded `Workflow` DAG, ASL cycle check, `StepEnvelope` circuit breakers); strands-agents 1.65.0 with stub model and ToolSimulator; `agentcore dev` (bedrock-agentcore-starter-toolkit 0.3.14) | PR mocked, nightly real | < 5 min PR | 1 (`jobs`, `hitl`); 2 (`agents`) |
| L5a Integration and API | testcontainers 4.15.0 (Postgres `migrate up -> down -> up`), schemathesis 4.33.4 against OpenAPI contracts, mock SAP OData fault injection | PR (containers), nightly | < 8 min | 1 |
| L5b Recipes | `pytest-copie` (pin pending in [versions.md](versions.md)) generates `doc-ai-erp` → `uv sync`, `cdk synth`, generated tests; `copier update` incl. `onech:owned-by-customer` conflict test | PR (one answer set), nightly (full matrix) | < 8 min | 1 |
| L6 Deployed (nightly) | Fresh-account deploy of standard, budget and strict stacks in ap-southeast-1; preflight; SnapStart `python3.14` check; tenant isolation suite (Phase 2+) | nightly | < 30 min deploy | 1 |
| L7 Quality and go-live | Golden sets with 95% Wilson CI lower bound (`K >= 3`; strands-agents-evals 1.11.0, deepeval 4.3.4, ragas 0.4.4, inspect-ai 0.3.291); judge calibration (TPR/TNR ≥ 0.85, kappa ≥ 0.6) | nightly, release, go-live | per deal | 1 |
| Performance | k6 v2.4.0 (API), locust 2.47.0 (Python load), Bedrock token and cost budgets | release, go-live | — | 1 |
| UX and accessibility | @playwright/test 1.65.1, @axe-core/playwright 4.14.0 | nightly | — | 2 (chat UIs), 3 (UI packages) |
| Security and red team | garak 0.17.1, pyrit 1.2.1; gitleaks v8.30.1, detect-secrets 1.5.0; checkov; bandit/pip-audit/osv-scanner/trivy (pins pending); Bedrock Guardrails tier per profile | PR (secrets/SAST), nightly, release | — | 1 (redteam LLM: 2) |
| Supply chain and licences | cyclonedx-bom 9.0.0, @cyclonedx/cyclonedx-npm 7.0.1, pip-licenses 5.5.5, license-checker-rseidelsohn 5.0.1 | release | — | 1 |

## Phase 1 must-pass list

Phase 1 is done when these pass on the ported Doc-AI repo:

1. **L0–L5b green on every PR** within the 15-minute budget, with no AWS credentials in CI (L4 `TestState` for `jobs`/`hitl`, L5a `testcontainers` Postgres `migrate up -> down -> up` + `schemathesis`, L5b `doc-ai-erp` `pytest-copie` generation).
2. **CLI contract & exit-code matrix**: all exit codes (`0, 1, 3, 4, 5, 6, 7, 10, 11, 12, 13, 14, 15, 64, 130`) covered with negative fixtures; every `--output json` validates against its schema with zero stdout log/warning leakage; `< 100 ms` `--help` startup; closed stdin / `SIGPIPE` clean; run-twice byte-identical.
3. **Dependency tree, scope refusal & boundedness**: `compose` is deterministic (Hypothesis); DAG diamond-pruning preserves shared leaves; cycle detection, open-ended/ill-defined requirements, and overlapping S3 trigger prefixes exit `10` with custom-agent-harness remediation; orphan check fails on undeclared resources/extras while honoring declared escape hatches; a project with no SAP input synthesizes zero SAP resources.
4. **CDK & stateful safety**: `cdk-nag` and `cfn-guard` clean (or each suppression documented); logical-ID stability diff enforces exit `15` on stateful resource replace/delete without `--allow-replace`.
5. **Region, residency & overlay invariants**: `data_residency: region_only` refuses any `global.*` model ID and any geo profile outside `policy.yaml` `geo_allowed` at both compose/synth time **and** runtime (`llm.model_for()` / `llm.converse()`); `environments:` overlays deep-merge and cannot weaken `policy.yaml` invariants; YAML leading-zero account IDs preserved as strings.
6. **Strict profile**: judge runs on Nova Pro (APAC geo) only when `geo_allowed: [judge, guardrails]`; otherwise the in-region Claude judge, with calibration recorded.
7. **Doc-AI, ASEAN currencies & SAP resilience**: per-language Doc-AI and PII cases for EN, TH, VI, MS, ID, and TL (Textract for supported languages, `vision_llm` otherwise; Presidio + LLM recogniser catches seeded PII in all six); ASEAN minor-unit currency codec tests (`IDR`/`VND` 0-decimal vs `SGD`/`MYR`/`PHP`/`THB` 2-decimal); `docai.preprocess` rejects ZIP-slip, zip bombs, and corrupt PDFs; SAP mock OData fault-injection tests post-commit timeout idempotency, CSRF/session expiry, and 429/503 backoff.
8. **Pipeline circuit breakers**: `StepEnvelope` S3 claim-check handoff, `max_steps`, `max_cost_usd`, `max_wall_seconds`, `hop_count`, and `LoopDetectedError` verified in L1/L4; S3 `onech:generated=true` anti-recursion verified.
9. **Golden set & Excel**: `doc-ai-erp` golden set passes on the 95% Wilson CI lower bound; template Excel output matches its fixture.
10. **Nightly deploy & supply chain**: fresh-account deploy of standard, budget and strict stacks in under 30 minutes (including SnapStart `python3.14` verification); `gitleaks`, `detect-secrets`, SAST/SCA, and licence gate clean; SBOMs produced.

For detailed test rules (executed test-case count + coverage + CODEOWNERS instead of raw assertion count), performance budgets, eval methodology, UX/DX, and security controls, see [spec.md#testing](spec.md#testing).
