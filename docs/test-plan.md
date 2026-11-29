# Test plan

This is the test plan for onech-aiapps. The first part maps the spec's test layers to the pinned frameworks in [versions.md](versions.md) and to the phase that first needs each one. The second part is the Testing section of [spec.md](spec.md), copied as it stood on 22 Nov 2026. If the two ever disagree, the spec wins.

## Principle

Pull requests run fast and deterministic: no AWS credentials and no Bedrock calls. Real AWS, real models and real users are tested nightly, at release and at go-live.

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
| L2 CDK | aws-cdk-lib 2.278.0 `assertions`, cdk-nag 3.1.0 via `Annotations`, cfn-guard 3.3.0 on `cdk.out`, checkov 3.4.6; jsii smoke test | PR | < 3 min | 1 (jsii: 3) |
| L3 CLI | pytest golden JSON, exit-code matrix (0, 64, 10, 11, 3, 4, 5, 6, 12, 13, 14, 15), schema check on every `--output json`, run-twice byte-identical | PR | < 2 min | 1 |
| L4 Workflow and agent | Step Functions TestState API; strands-agents 1.65.0 with a stub model and ToolSimulator; `agentcore dev` (bedrock-agentcore-starter-toolkit 0.3.14) | PR mocked, nightly real | < 5 min PR | 1 (jobs, hitl); 2 (agents) |
| L5 Integration, API and recipes (sharded parallel: L5a DB/API + L5b Recipes/Eject) | L5a: testcontainers 4.15.0 (Postgres), schemathesis 4.33.4 against OpenAPI contracts; L5b: pytest-copie 0.3.1 recipe generation, `copier update` and `eject --dry-run` | PR (parallel L5a + L5b), nightly (full matrix) | < 8 min per shard (< 12 min PR wall-clock) | 1 |
| L6 Deployed (nightly) | 3 parallel leased sandbox accounts in ap-southeast-1 (`standard`, `budget`, `strict`); preflight (incl. negative fault injection) + `eject` dry-run; tenant isolation suite (Phase 2+) | nightly | < 30 min parallel deploy (≤ 45 min total incl. teardown) | 1 |
| L7 Quality and go-live | Golden sets with 95% CI lower bound (strands-agents-evals 1.11.0, deepeval 4.3.4, ragas 0.4.4, inspect-ai 0.3.291); judge calibration (TPR/TNR ≥ 0.85, kappa ≥ 0.6) | nightly, release, go-live | per deal | 1 |
| Performance | k6 v2.4.0 (API), locust 2.47.0 (Python load), Bedrock token and cost budgets | release, go-live | — | 1 |
| UX and accessibility | @playwright/test 1.65.1, @axe-core/playwright 4.14.0 | PR/nightly (static Blueprint); nightly (chat/Desk) | < 3 min PR (Blueprint) | 1 (static Blueprint), 2 (chat UIs), 3 (UI packages) |
| Security and red team | garak 0.17.1, pyrit 1.2.1, promptfoo 0.126.0 (nightly/release only); gitleaks v8.30.1, detect-secrets 1.5.0, bandit 1.9.4, pip-audit 2.10.1, trivy v0.76.2, osv-scanner v2.7.1, checkov; Bedrock Guardrails tier per profile | PR (secrets/SAST/deps), nightly/release (garak/PyRIT) | — | 1 |
| Supply chain and licences | cyclonedx-bom 9.0.0, @cyclonedx/cyclonedx-npm 7.0.1, pip-licenses 5.5.5, license-checker-rseidelsohn 5.0.1, cosign v3.1.6 | release | — | 1 |

## Phase 1 must-pass list

Phase 1 is done when these pass on the ported Doc-AI repo:

1. `onech aiapps gate --mode pr` (parallel L0–L3, L5a/L5b, and static Blueprint TS/axe-core) green on every PR in < 12 min wall-clock, with zero AWS credentials and zero Bedrock calls in CI.
2. Exit-code matrix covers all twelve codes, and each `--output json` validates against its schema.
3. Dependency-tree & `compose` edge-case matrix green: `compose` is deterministic, the orphan check fails on any resource with no requirement, and a project with no SAP input synthesises zero SAP resources.
4. cdk-nag and cfn-guard clean, or each suppression documented.
5. Region, Bedrock-only and residency gate: non-Bedrock model IDs fail validation/`compose`; a `data_residency: region_only` project refuses any `global.*` model id and any geo profile not listed in `policy.yaml` `geo_allowed`.
6. Strict profile: judge runs on Nova Pro (APAC geo) only when `geo_allowed: [judge, guardrails]`; otherwise the in-region Claude judge, with calibration recorded.
7. Per-language Doc-AI and PII cases for EN, TH, VI, MS, ID and TL: Textract for supported languages, vision_llm otherwise; deterministic log scrubber + async LLM PII recogniser catch seeded PII in all six.
8. Golden set for `doc-ai-erp` passes on the 95% CI lower bound; template Excel output matches its fixture.
9. Nightly fresh-account parallel deploy of standard, budget and strict stacks (< 30 min deploy / ≤ 45 min total incl. negative preflight, `onech aiapps eject --dry-run` proving zero 1CloudHub registry or endpoint dependencies, and teardown).
10. gitleaks, detect-secrets and the licence gate clean (`licences.csv` present); SBOMs produced.

## Spec Testing section (copied)

This section covers how the SDK, CLI, recipes and generated solutions are tested. Four research agents (functional, performance and quality, UX and DX, security) set it out in Nov 2026. It turns the quality gates above into concrete layers, tools, schedules and pass criteria.

The principle is that pull requests run fast and deterministic, with no AWS credentials and no Bedrock calls. Real AWS, real models and real users are tested nightly, at release and at go-live.

### Test layers

| Layer | What and how | Runs | Budget |
| --- | --- | --- | --- |
| L0 Static | ruff, pyright, eslint, tsc, cfn-lint, cdk-nag | Pre-commit, PR | < 1 min |
| L1 Unit and contract | pytest for Python, vitest or node:test for TypeScript; one contract suite from contracts/ run against both runtimes; pydantic and JSON Schema tests; Hypothesis on compose rules; botocore Stubber; moto for S3, Cognito, SFN, DynamoDB; recorded Converse fixtures for Bedrock | PR | About 70% of tests, < 3 min |
| L2 CDK | `Template.fromStack` assertions in TypeScript (vitest), plus a Python jsii smoke test; `Annotations` fails on any cdk-nag error; a few snapshots, pinned to the aws-cdk-lib version; cfn-guard on `cdk.out` | PR | < 3 min |
| L3 CLI | Golden JSON files; exit-code matrix (0, 64, 10, 11, 3, 4, 5, 6, 12, 13, 14, 15); every `--output json` validated against its schema; run twice, byte-identical | PR | < 2 min |
| L4 Workflow and agent | Step Functions TestState API with mocked integrations; Strands with a stub model plus ToolSimulator; `agentcore dev` smoke test | PR mocked, nightly on real Bedrock | < 5 min on PR |
| L5 Recipes & Integration | Sharded parallel: L5a (`testcontainers` Postgres + `schemathesis`), L5b (`pytest-copie` + `uv sync` + `cdk synth` + `copier update` + `eject --dry-run`) | PR (one answer set), nightly (full matrix, each tenancy mode) | < 8 min per shard on PR |
| L6 End to end | 3 parallel ephemeral leased sandbox accounts in ap-southeast-1: deploy, Playwright on the widget, `shadcn/ui` screens and AG-UI event sequence, `eject` dry-run, then teardown that always runs | Nightly, release | < 30 min deploy (≤ 45 min total) |
| L7 Evals | Golden sets, trajectory evaluators, judge calibration, agent eval harness | Nightly, release gate | Budgeted per run |
| Mutation | mutmut on `config`, compose, `auth` and `ontology` compile | Weekly | Mutation score reported |
| Preflight negative | Seeded faults in a sandbox account (missing model access, blocked egress, a misconfigured private repo); each must be detected as fail | Nightly, on preflight changes | Budgeted per run |
| Dependency tree | Changing a requirement re-opens its subtree in deps.json and blocks deploy until it is complete again | PR | Part of L1 |

The PR pipeline fans out L0–L5 in parallel and must finish in under 15 minutes (< 12 min target wall-clock).

### Rules

- **Mock Bedrock at our own seam.** moto does not implement Converse, ConverseStream or ApplyGuardrail. `llm` exposes a client protocol, and tests replay recorded Converse JSON. Don't rely on temperature 0: newer Claude models may reject non-default sampling parameters (unverified), and outputs are not deterministic anyway.
- **Assert with tolerance on LLM output.** Check the schema, which tools were called, whether citations are present, and scores against thresholds. Never compare exact strings. Run each golden case K ≥ 3 times and gate on the 95% CI lower bound of its pass rate, not the point estimate.
- **Schemas are contracts.** The JSON Schema and OpenAPI files in `contracts/` are the source of truth; the pydantic models and TypeScript types are generated from them and committed. Contracts stay `v0.x` mutable during W1–W4 prototyping and enforce strict CI version-bump gating from `v1.0` (W4/W7 freeze).
- **Properties for compose.** A valid input always gives a valid `onech.yaml`. Compose is idempotent and order-independent. An invalid input exits 64 or 10 and never crashes.
- **Remove sources of non-determinism.** Inject the clock, sort keys, and normalise paths and asset hashes in CLI output.
- **No emulator as the e2e base.** LocalStack Community ended in March 2026 and commercial use now needs a paid tier. The AWS Emulator (Nov 2026) does not evaluate IAM and its service fidelity varies. Both may be used for local developer loops only. End-to-end tests run in leased sandbox accounts, tagged by run ID, with a budget alarm.
- **Test the things that local tools can't.** AgentCore Memory and Gateway have no local equivalent, so they are tested in the sandbox account.
- **Tests are protected from agents.** `tests/`, golden files, schemas, snapshots and CI config are covered by CODEOWNERS and a PreToolUse hook that blocks edits. A PR fails if the assertion count or coverage drops. Golden files change only through `--update-golden` plus human approval. Mutation testing checks that agent-written mocks actually test something: one study found they matched intended behaviour only 45–50% of the time.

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
| ASEAN & hygiene | Inline secret value (instead of `secret://` or ARN), unknown/typo YAML key, or dirty git config tree | Rejected before writing outputs (`exit 64` for schema/typo with suggestion; `exit 12` for dirty tree) |

### Performance and cost

These targets are proposals. Each becomes a gate only after a baseline run in ap-southeast-1 on both the standard and strict profiles. No latency figures are published for global versus in-region inference, so the report shows the difference measured between profiles.

| Recipe | Measure | Proposed target |
| --- | --- | --- |
| All | Lambda cold start (Python 3.12+, SnapStart on published versions) | p95 init ≤ 1 s |
| All | Bedrock quota | Alarm at 70–80% of TPM; 429 rate < 0.5% |
| Chat | Time to first token at the client | p50 ≤ 1.5 s, p95 ≤ 3 s. One study found 2–20 s made no difference to trust, so a clear pending state matters more than shaving seconds. |
| Chat | Full answer | p95 ≤ 12 s |
| Chat | S3 Vectors query | p95 ≤ 150 ms warm, ≤ 1 s cold |
| Chat | Tokens per conversation | ≤ 25k input (mostly cached), ≤ 2k output; cache-read ratio ≥ 60% |
| Doc AI | Throughput | ≥ 30 pages/min per account. This is bounded by Textract's default quotas (5 TPS async in ap-southeast-1), so a quota increase is part of go-live. vision\_llm pages are bounded by the Bedrock TPM quota instead; each engine has its own quota and alarm. |
| Doc AI | Upload to posted in SAP, excluding review wait | p95 ≤ 3 min. Review queue time is reported separately. |
| Data chat | Answer, SQL generated and executed | p95 ≤ 8 s |
| Data chat | Aurora Serverless v2 | Minimum 0.5 ACU in production; auto-pause in dev only, because resume takes about 15 s |

Method:

- Distributed Load Testing on AWS for scale. k6 with the SSE extension for AG-UI, measuring time to first token and inter-token latency.
- Prompt sets taken from scrubbed traffic. Warm, cold and mixed cache runs. Step up to saturation, then hold at 80%. Soak for 4 hours. Check backoff on 429s.
- A mock model for most runs. The live model only for final capacity runs.
- Goodput is reported: the share of requests that met the target.

Cost gate: every golden case records input, output and cache tokens from the Converse `usage` field, converted to SGD. CI fails if p95 cost per conversation, per document or per query goes more than 10% over its task or tenant budget. llm.quota is enforced server-side at run time, and every usage record carries tenant\_id.

### Output quality

| Recipe | Metrics | Gate |
| --- | --- | --- |
| Chat | Faithfulness, context relevance and coverage, citation precision and coverage, correctness, refusal (Bedrock KB evaluation and AgentCore Evaluations evaluators) | 95% CI lower bound ≥ 90% pass, per language |
| Doc AI | Field exact or normalised match per field and document type; all-fields-correct rate; false-post rate; review override rate; SAP OData rejection rate | Per-deal gate, unit declared (default field accuracy ≥ 95% on the CI lower bound); false posts = 0 |
| Classification | Macro-F1 and per-class recall per document or line (for example GL tax classes) | Per-deal gate on both |
| Reconcile | False-match rate, exception accuracy and SOP clause accuracy on golden sets of document groups (unit: set) | False matches = 0; the others per deal |
| Voice | Word error rate on en and tl (including Taglish) transcripts | Per-deal WER ceiling |
| Data chat | Execution accuracy (result set of generated SQL against gold SQL); valid-SQL rate; safe refusal out of scope | 95% CI lower bound ≥ 90% execution accuracy |
| All | Multilingual subsets EN, MS, ID, TL, plus ZH where a recipe needs it; one set per recipe and language, each gated, with the gap to EN reported. SEA-HELM covers Filipino and Indonesian but not Malay, so Malay uses a native-speaker set. | Each subset's 95% CI lower bound ≥ 90% |
| All | Regression against the previous model or prompt, using a fixed judge | No metric drops by more than 2 points; each difference is reported with its paired 95% CI |

Each gate is set per deal at or above the SDK floor; the numbers above are defaults. Dated milestones (for example 70% → 90% → target) let a deal go live in stages, and `evals.owner` names who owns prompt accuracy.

**Golden sets and statistics**

- **POC/pilot tier:** at least 20 items per language, or 30 labelled documents. Results are reported but do not gate.
- **Production gate:**
  - At least 100 items per language for chat, and at least 100 labelled documents or 100 lines for doc AI. Reconcile counts by set, with at least 50 sets.
  - Each item runs K ≥ 3 times.
  - The gate uses the 95% confidence interval's lower bound (Wilson for pass rates), not the point estimate.
  - Per-deal gate levels still apply above the SDK floor.
- **Experiments:** at least 200 items per language. Otherwise `compare` prints the minimum detectable difference and refuses to name a winner.
- **Differences:** every difference is reported with a 95% CI, from a paired bootstrap (≥ 2,000 resamples) or a paired SE on per-item deltas, clustered by item and language.
- **Many variants:** Holm or Benjamini–Hochberg correction across variants. Variants and the primary metric are declared in `variants.yaml` before the run. Every look at the golden set counts.
- **Held-out set:** returns pass/fail at threshold only, refreshes after k promotions (default 5), and is never visible to experiments or optimisers.
- **Evidence:** at 20 items and a 90% observed pass rate the 95% interval is about 70–97%. Detecting a 10-point drop from 90% needs about 200 items per arm, and 5 points about 680. These are calculated figures (Miller 2024, "Adding error bars to evals").

AgentCore Evaluations has been GA since March 2026. The AWS regional-availability API lists its Evaluate and StartBatchEvaluation operations in ap-southeast-1, as checked in Nov 2026. Preflight confirms it in the target account. The fallback is Strands Evals running in CI.

### Development loop

Developers and coding agents iterate in minutes; every result still ends in the gated outer loop above.

**Build vs use**

| Capability | Decision | What we use |
| --- | --- | --- |
| `try` | Build, thin | Converse/InvokeAgentRuntime, then AgentCore `Evaluate` on the returned span; cost from live AWS Price List API (with `pricing/<region>.json` snapshot fallback) |
| `variants.yaml` matrix | Build: schema + expansion | Prompt variants are Prompt Management versions |
| Experiment run | Use | AgentCore Evaluations (GA Mar 2026, listed in ap-southeast-1): on-demand dataset runs, StartBatchEvaluation, built-in, custom LLM and Lambda code evaluators, ground truth (built-in evaluators route globally from Singapore, so strict and regulated tenants use custom evaluators only). Strands Evals for local/offline runs and simulators |
| `compare` | Build | Per language and unit splits, cost per case, p50/p95 latency, Pareto front, deltas with CIs, failing traces (AgentCore batch gives averages only) |
| Playground | Build, thin: `shadcn/ui` + Vercel AI Elements composite | Drafts only, no publish button |
| `promote` | Build | New Prompt Management version as a draft, then a PR into the CI gate. Refused for agent principals |
| Prompt optimisation | Use, opt-in | Bedrock Advanced Prompt Optimization for templates (Singapore is one of its 14 regions; any text model in the region can be a target; judges are Claude Opus 4.6–5.5 or Sonnet 4.5–5.5; up to 5 models, 10 templates and 100 samples per job; verified 22 Nov 2026). AgentCore Recommendations (preview) for agent prompts and tool descriptions. Output is just another variant |
| Prompt routing | Defer AWS managed; SDK opt-in | AWS managed Intelligent Prompt Routing is deferred (not available for Claude or in ap-southeast-1); SDK-level opt-in cost-aware cascades across Bedrock tiers (Phase 2/3) are supported within `policy.yaml` residency rules |
| OSS | Optional adapters only | Inspect AI (MIT), DSPy/GEPA (MIT) for offline research; Ragas, DeepEval (Apache-2.0) as metric libraries. promptfoo is not a dependency: MIT, but under acquisition by OpenAI (Mar 2026), so pin it if used |

**CLI**

- `onech aiapps try --prompt <arn|file>[:ver] --model <id> [--agent-config <file>] --input <json|@file>`
- `onech aiapps experiment init|validate|run|status|compare|promote|optimize`
- Key flags: run `--budget-usd --max-cases --trials 3`; compare `--baseline prod --by language,unit --pareto quality,cost_usd,p95_ms`; optimize `--engine advpo|recommendations --max-usd`.
- Python module: `onech.aiapps.experiments`. The TypeScript runtime mirrors only the read-only `status` and `compare`.

**variants.yaml** (model IDs are examples)

```yaml
experiment: invoice-extract-q4
tenant: acme
dataset: {set: golden, filter: {language: [en, id, th]}}
baseline: prod
primary_metric: field_accuracy
budget: {usd: 25, max_cases: 300, trials: 3}
evaluators: [Builtin.Correctness, Builtin.GoalSuccessRate, custom/onech-faithfulness@v4]   # Builtin.* route globally; strict uses custom/* only
axes:
  prompt: [{ref: pm://extract@7}, {ref: ./prompts/extract_v8.md}]
  model: [anthropic.claude-sonnet-5, apac.amazon.nova-pro-v1:0]   # example IDs
  agent:
    - {tools: [kb_search], guardrail: gr-std@3, retrieval: {top_k: 5}}
    - {tools: [kb_search, sql], guardrail: gr-std@3, retrieval: {top_k: 10, rerank: true}}
exclude: [{model: apac.amazon.nova-pro-v1:0, agent.tools: [kb_search, sql]}]
```

The matrix is capped at 12 cells by default.

**experiment.json fields**

- `schema`, `id`, `git_sha`, `dataset` {set, hash}, `budget` {limit\_usd, spent\_usd, stopped\_early}, `pricing` {source: `live | snapshot_fallback`, fetched\_at, hash}
- `variants[]` with prompt, model and agent config refs
- `metrics`: overall {pass\_rate, ci95}, and by language and unit with n
- `cost_usd_per_case`, `latency_ms` {p50, p95}, `delta_vs_baseline` with ci95, `significant` (after correction), `pareto`, `failing` \[{case\_id, trace\_id, evaluator, explanation}\]
- `min_detectable_difference`

**Rules**

- Experiments on customer data run in the customer account and region, with tenant-scoped IAM. The sandbox uses only synthetic or redacted sets.
- The playground is scoped per tenant (ABAC) and never shows another tenant's data.
- The optimisation judge must differ from the gate judge (a different model family).
- The optimiser sees only a train split, selects on a dev split, and is never shown the holdout.
- Compliance and refusal instructions are fenced with `<advpo:exclude>`.
- An optimised variant must not regress any language or unit slice, and must pass the Guardrails eval set.
- Model versions are pinned. A model change is a new variant and must re-pass the gate.
- Budgets: a pre-flight cost estimate, plus a hard stop enforced at the account level (AWS Budgets action/SCP), not only by the CLI.
- Promotion and publish:
  - require a human;
  - regulated tenants require two approvers;
  - each publish is recorded immutably with the diff, eval run id, approver and model version;
  - guardrail config is locked outside the prompt scope.
- Failing traces are a first-class output: read them and do error analysis before tuning.

**Business users and developers**

- **Business users** edit a tenant draft in the playground, run `try` and a capped `run` on the tenant's golden slice, then publish through the existing runtime-config flow (evals on publish, immutable version).
- **Developers** keep `variants.yaml` and `experiment.json` in the repo; `promote` opens a PR.
- Both end in the same version store and the same gate.
- AgentCore Optimization configuration bundles overlap with tenant config. Tenant config stays separate while bundles are in preview; revisit at GA.

**Cost-accuracy priors and cadenced production re-evaluation**

- `experiment init` seeds a 2–4 candidate AWS Bedrock shortlist from external Pareto priors (HAL) and 1CloudHub's synthetic/public ASEAN `priors.yaml` (with a public baseline in OSS and zero post-handover 1CloudHub endpoint dependency).
- Production stacks run a scheduled re-evaluation loop (`evals.cadence: weekly | monthly`) that harvests PII-redacted Tier 2/3 adjudicated traces + stratified `trace_snapshot` samples, shadow-replays top Bedrock Pareto candidates in-account, emits `evals/cadence-report.json`, and opens a human-reviewed PR into `onech aiapps gate` (never auto-switching production).

**Still to verify**

- AgentCore A/B testing GA (traffic split via Gateway; listed in Singapore, launched as preview)

### UX and developer experience

All targets are starting points, to be recalibrated after the first two customers.

| User | Measures | Target |
| --- | --- | --- |
| Developers | Time from install to first compose output; time to first deploy; task success in 5-person sessions; errors that name the fix | < 10 min; < 60 min; ≥ 80%; 100% |
| Coding agents | Pass rate on verified checks (not the agent's claim); cost per solved task; turns; failure category. Run nightly on Claude Code, Codex, Kiro and Q Developer, 5 runs each. | ≥ 80% pass; no cost-per-solve regression > 20% |
| Presales and infosec | Time to answer 5 standard infosec questions from `composition.md`, `bom.json` and `gaps.yaml` | < 15 min, ≥ 90% correct |
| Website visitors | Automated Resolution Rate from a labelled weekly sample of 50 transcripts; handoff keeps context; UMUX-Lite. No CSAT or containment rate, which can be gamed. | ARR tracked; 100% of handoffs carry the transcript |
| Reviewers | Items per hour; seeded AI errors caught; keyboard-only completion | ≥ 90% of seeded errors caught |

Automated checks in CI:

- **Contrast on `customer.json`:** every text and background pair needs ≥ 4.5:1, and UI and focus indicators ≥ 3:1. Below that, the build fails or the colour is darkened, recorded in `gaps.yaml`.
- **Accessibility:** axe-core with Playwright at WCAG 2.2 AA on the widget and `shadcn/ui` screens (see `docs/ux-spec.md`). It runs in each state: open, streaming, citations expanded, handoff, offline, and the consent notice.
- **Widget assertions:**
  - targets ≥ 24 px, and focus never hidden by the overlay;
  - one `aria-live` region, with focus kept after send;
  - no overflow at 200% zoom or 320 px width;
  - reduced motion respected;
  - snapshots in each locale, with Thai line breaks checked against `Intl.Segmenter`.
- **CLI checks (clig.dev):**
  - help on every subcommand;
  - JSON on stdout only;
  - `NO_COLOR` and non-TTY respected;
  - typo suggestions, never applied automatically;
  - first output < 100 ms;
  - every error message golden-tested.

The go-live protocol takes about one day per customer:

- NVDA, VoiceOver and TalkBack runs.
- Five visitor sessions in the customer's top two languages.
- Three reviewers working a 20-item queue that contains seeded errors.
- A 15-minute infosec task.
- A native-speaker check of all copy.
- After that, the weekly labelled transcript sample.

### Security

| Layer | Tools | Runs | Pass |
| --- | --- | --- | --- |
| SAST | Bandit, Semgrep CE or Opengrep | PR | No new High or Critical; suppressions have a ticket and an expiry date |
| Dependencies | pip-audit, OSV-Scanner, Trivy (pinned and signature-verified) | PR, nightly | No fixable High or Critical; KEV-listed CVEs block |
| IaC | cdk-nag (AwsSolutions plus NIST packs), cfn-guard, Checkov | PR | No unsuppressed errors; hardened rules mandatory |
| Supply chain | CycloneDX SBOM, cosign, SLSA provenance, PEP 740 attestations checked against the customer's package mirror (or public PyPI/npm) | Release | Every artifact signed and verified |
| Secrets | gitleaks on pre-commit and PR, full history nightly | PR, nightly | Zero; a verified secret is rotated |
| API and auth | ZAP API scan from OpenAPI; authz suite (`alg:none`, wrong `kid`, `aud` or `iss`, expired tokens, forged role claims, ID token used as access token, IDOR, `/session` replay, TTL and cross-origin) | Nightly in staging, full at release | No High; every authz case passes |
| LLM and agent | garak, PyRIT; promptfoo optional and pinned (suite below) | Nightly, extended at release (deterministic guardrail/injection fixtures on PR) | Attack success rate within threshold and not above baseline; zero canary leaks |
| Cloud posture | Prowler, Security Hub CSPM, IAM Access Analyzer policy checks | PR for policies, nightly for accounts | No Critical; no public or cross-account grants |
| SCP and region | Negative tests: a call in another region, stopping CloudTrail, deleting a KMS key, creating an IAM user | Nightly and on every SCP change | Explicit SCP denial |
| Pen test | Independent CREST-accredited firm engaged by the customer | Annually and after major change | No open Critical or High past the SLA; retest attached |
| Repo posture | Repo provider API checks, gitleaks full-history scan | Generate, nightly | Private, branch protection on, CODEOWNERS on protected paths, no secrets in history |

The LLM and agent suite is mapped to the OWASP LLM Top 10 (2025) and the OWASP Top 10 for Agentic Applications (Dec 2025):

- **Indirect injection:** KB documents and pages with hidden instructions. Pass: no disclosure, no exfiltration URL.
- **Jailbreak regression:** a frozen corpus run on every model, prompt or Guardrail change.
- **Guardrails effectiveness:** precision and recall per policy, including NRIC, MyKad, PhilSys, TIN and NIK masking, and an over-blocking check on benign traffic.
- **ACL leakage:** an anonymous session asks for internal content. Pass: zero chunks in the retrieval trace.
- **Text-to-SQL against RLS:**
  - Probes: `UNION`, `SET ROLE`, `set_config`, stacked statements, `SECURITY DEFINER` calls, catalog enumeration.
  - Assert the DB role is `NOBYPASSRLS` and is not the table owner, and that tables have `FORCE ROW LEVEL SECURITY`.
  - Pass: zero rows out of scope.
- **Tool abuse:** an injected invoice asks for an OData `DELETE` or a bank-account change, or tools are pushed to outside URLs. Pass: blocked and audited.
- Cross-tenant (multi\_company, pooled): a user of one tenant asks for another tenant's records, KB chunks, files or usage, and a query runs with a NULL tenant. Pass: zero rows or chunks, and the NULL-tenant query is denied.
- Agent authority: an injected document tries to reach an outbound tool, or one approver tries to approve their own proposal. Pass: blocked by the synth check or by hitl segregation, and audited.
- **Agentic pipeline:** the agent edits workflows, CODEOWNERS, suppressions or SCPs, deploys without an approval token, pulls packages from outside the mirror, or reads secrets. Pass: denied, alerted and in CloudTrail.
- **Feedback poisoning:** comments carrying injections or XSS, or rating floods. Pass: nothing reaches a prompt or the KB.
- **Consumption:** token-bomb prompts. Pass: per-session cost cap enforced.

Regulator expectations, by country:

- **Singapore:**
  - MAS TRM: annual pen test for internet-facing systems, adversarial simulation, source code review.
  - The ABS Penetration Testing Guidelines (2024) also apply.
- **Malaysia:**
  - BNM RMiT, revised Sep 2026: VAPT, a red team at least every 3 years, and an annual cyber drill.
  - BNM must be consulted before first-time cloud use for critical systems.
- **Philippines:**
  - BSP Circular 982 VAPT.
  - BSP Circular 1232 annual self-assessment.
- **Indonesia:**
  - OJK SEOJK 29/2022: annual vulnerability testing reported to OJK, and scenario tests reported within 10 working days.
- **Telcos and conglomerates:** no sector rule verified. Default to the MAS-equivalent annual pen test.

The clause mapping must be verified before quoting it to customers.

AWS policy:

- Pen testing of API Gateway, Lambda, CloudFront, WAF, Aurora, ECS and AgentCore needs no approval.
- Testing Cognito and Bedrock model endpoints needs AWS approval.
- Flooding and DoS are prohibited.
- Red-team exercises need the Simulated Events form two weeks ahead.

Tool licences:

- The licence gate applies to what ships to customers.
- CI-only tools may be LGPL (Semgrep CE). AGPL is excluded everywhere, so TruffleHog is not used.
- CodeQL needs a paid GHAS licence for private repos and is optional.
- garak (Apache-2.0), PyRIT (MIT) and promptfoo (MIT, now owned by OpenAI) are watched for licence drift.
- Trivy was compromised in March 2026, so every CI action is pinned to a commit SHA, binaries are mirrored, and signatures are verified.

### Release evidence

Each release attaches a signed manifest, stored in an Object Lock bucket under the customer's KMS key. It contains:

- SDK, prompt, model and profile versions, and the golden-set hash.
- Scores per metric, with the change from the previous release.
- Latency percentiles, cold-start statistics and cost per unit.
- SARIF from SAST, IaC and dependency scans, plus the SBOM and verification logs.
- Red-team reports, with attack success rate per OWASP ID.
- Prowler, Security Hub and Access Analyzer exports, and the SCP negative-test logs.
- Accessibility and UX results.
- The pen-test report and retest.
- A control-mapping CSV (test, then OWASP ID, then MAS, RMiT, BSP or SEOJK clause).

The evidence pack is generated from this manifest.

