# onech-aiapps (1CloudHub AI apps SDK): build spec

Nov 21, 2026 · @Ramakrishna Phani

## Purpose and principles

The SDK turns the 17 features rebuilt across 1CloudHub's AI deals into five published packages plus upgradable recipes. The target is a Doc-AI or chatbot deal delivered in about 3 weeks with 20 presales person-days or fewer (today: \~43 days, n=4).

**Name:** `onech-aiapps` is the first SDK under the `onech` umbrella. Future SDKs (for example data, SAP, migration) follow the same pattern: Python namespace `onech.<sdk>`, CDK package `onech-<sdk>-cdk`, UI scope `@onech/<sdk>-*`, CLI `onech <sdk> …`, and their own section in the shared `onech.yaml`.

**What it is:** a developer kit used by 1CloudHub delivery teams and their coding agents. By default (`aiapps.tenancy.mode: pooled`; see [decisions/0001-pooled-control-plane-default.md](../decisions/0001-pooled-control-plane-default.md)) it runs a pooled 1CloudHub `ControlPlane` (tenant registry, audited onboarding, metering and server-side quotas) paired with a pooled Data Plane (`FORCE RLS` + per-tenant KMS) or an optional customer-account BYOA Data Plane (`byoa: true`). Two standalone modes are opt-in: `multi_company` (several companies or BUs of one customer in one customer account) and `single` (one dedicated customer AWS account without a shared `ControlPlane`); see Tenancy under Configuration. The SDK targets the app layer: ERP-side work (ABAP, BTP) stays customer or SAP-team scope and is outside SDK savings.

**Lean rules**

1. No servers to run: AWS managed services and libraries only.
2. One choice per concern, AWS-native first. Open source only where AWS has no fit. All foundation models and embeddings are invoked exclusively through **AWS Bedrock** (no direct external model-provider APIs); non-Bedrock model IDs fail validation and `compose`.
3. One region: ap-southeast-1 (Singapore) is the default for every resource and all stored data. A customer may set another AWS region in onech.yaml (aiapps.region) where every service and model its stack needs is available; residency, SCP and synth rules then apply to that region. The synth step fails if a service or model isn't available in the chosen region. The one default exception is model inference on the standard profile (global cross-region, recorded in `composition.md`; see Configuration).
4. A capability enters the SDK only after 3 or more distinct customer groups (not deals) have needed it; otherwise it stays in a recipe, and repeats within one group go on the watchlist. Cross-cutting controls are exempt: residency, PII handling, auth, data, ontology and feedback.
5. Per-customer differences live in config (`onech.yaml`, `customer.json`), never in forks.
6. Every model or prompt change passes the eval gate: SDK and recipe changes before release, and tenant runtime config (prompts, document types, rules) at publish, on that tenant's sample set (see Runtime config under Configuration).
7. Licence gate: MIT, Apache-2.0, BSD, ISC or MIT-0. LGPL only under a written exception: the dependency is unmodified, dynamically linked and listed in `licences.csv` with the exception noted (today: psycopg 3; psycopg2 only under the same exception, otherwise use psycopg 3). MPL-2.0 is allowed for unmodified files, and HPND is allowed. No AGPL, fair-code, ELv2 or branding-clause licences.

## Architecture

&#91;embedded content: SDK architecture · 5 packages, CLI, recipes, config, AWS services\]

Recipes compose the five packages; one config file drives both runtime and infrastructure; nothing runs outside managed AWS services (in 1CloudHub's pooled Control Plane / Data Plane by default, or in the customer's own AWS account for `byoa: true`, `multi_company`, or `single` tenancy). See [deployment-architecture.md](deployment-architecture.md) for the full component-by-component topology.

## Packages and modules

Five published packages (Python runtime, TypeScript runtime, CDK, UI and chat widget) carry all 17 common features; anything used by fewer than 3 customer groups lives in a recipe. Contracts are language-neutral JSON Schema and OpenAPI files in `contracts/` and are the source of truth: the pydantic models and the TypeScript types are generated from them, and both runtimes pass the same contract suites.

`onech-aiapps`: thin Python runtime (`import onech.aiapps`; Lambda and AgentCore), sync-first in Phase 1 (async clients added in Phase 2 with `agents`). Core deps: `boto3`, `aws-lambda-powertools`, `pydantic`, `pydantic-settings`, `jsonschema`, `opentelemetry-sdk` (keeps Lambda assets well under 250 MB / 1 s cold start). Phase 1 optional extras (installed only when activated in `onech.yaml`; verified by the orphan check): `[db]` `psycopg` 3 (dynamic-linked / pure-Python under the LGPL licence exception, not `psycopg[binary]`) + `alembic`; `[docai]` `pypdfium2`; `[excel]` `xlsxwriter`, `openpyxl`; `[sap]` `pyodata`, `httpx`; `[pii]` `presidio-analyzer`, `presidio-anonymizer`. Phase 2 extras: `[agents]` `strands-agents`, `sqlglot`; `[voice]` Amazon Transcribe (en, tl, th, vi, ms, id), with Transcribe PII redaction for en and the SDK custom recogniser for the other locales; `[data]` the landing pipeline; `[connectors]` `dlt`, Databricks (`delta-sharing`, `databricks-sql-connector`); `[ontology]` the ontology linter, drift check and compiler. The CLI ships as a separate distribution (`onech-aiapps-cli`) with lazy subcommand imports so it is never bundled in Lambda assets and meets the `< 100 ms` startup target.

| Module | Public surface | Common features covered |
| --- | --- | --- |
| `onech.aiapps.api` | `app()` Powertools REST resolver, `require_role()`, `current_user()`, `paginate()`, `export(rows, fmt)` | RBAC, CSV/Excel export, RFC 7807 error mapping |
| `onech.aiapps.auth` | `list_users`, `invite`, `set_groups`, `disable` (Cognito admin) | User/role admin |
| `onech.aiapps.db` | `connect()`, `migrate()`, `enable_audit(table)`, `records(table)`, `tenant_scope(tenant_id)`, SnapStart `before_snapshot`/`after_restore` hooks | Records/history list, audit trail, tenant scope |
| `onech.aiapps.storage` | `presign_upload`, `presign_download`, `@on_s3_event` (ignores `onech:generated=true` objects and enforces `hop_count`) | Presigned upload, loop-safe S3 event ingestion |
| `onech.aiapps.llm` | `LlmClient` / `converse()`, `extract(doc, Schema)`, `classify(text, labels)`, `model_for(task)`, `get_prompt(key, ver)`, `usage(tenant_id)` | Prompt management, per-task/per-run/per-tenant budgets, classification, runtime residency enforcement |
| `onech.aiapps.jobs` | `StepEnvelope[T]`, `ArtifactRef` (S3 claim-check), `@jobs.step`, `ExecutionLimits`, `start(kind, input)`, `wait_for_human(token)`, `complete(token, out)`, `status(id)` | Bounded DAG orchestration, custom ML/compute step seam, loop/cost/deadline circuit breakers |
| `onech.aiapps.hitl` | `create_review`, `get_review`, `submit_review` (field diff to audit), approve (quorum; proposer ≠ approver) | HITL review/edit of extracted fields or pipeline outputs |
| `onech.aiapps.kpi` | `register(name, sql)`, `kpi_endpoint()` | KPI dashboard |
| `onech.aiapps.docai` | `preprocess` (rotation, TIFF, safe ZIP bundles with zip-slip/bomb limits), `render_pages`, `ocr(engine)`, `select_pages`, `extract_pages`, `consolidate`, `validate`, `rows` (Excel/CSV), `to_template_xlsx`, `transcribe` (\[voice\]) | Doc-AI recipes, document sets, tabular input, template Excel output, voice |
| `onech.aiapps.agents` | `make_agent(tools, prompt_key, limits)`, `serve_agui()`, `sql_tool(ro_dsn, schemas)`, `kb_tool(kb_id)` | NL-to-SQL chat, RAG, bounded turn/tool/loop caps |
| `onech.aiapps.sap` | `client(kind)`, `read_po`, `lookup`, `post_supplier_invoice` (prefill or post), `post_journal`, `b1_session`, `b1_post` | SAP reads, prefill and posting (16 SOWs) |
| `onech.aiapps.evals` | `golden_set`, `run_eval`, `judge` (pytest + Bedrock as judge), classification, match and WER metrics | Eval gate |
| `onech.aiapps.data` | run(source, mode), lineage(entity), delete\_subject(subject\_id) | Landing, PII redaction, lineage, erasure |
| `onech.aiapps.ontology` | load(), context\_for(), resolve\_term(), metric(), kb\_filter() | Business terms, metrics, RLS and KB filters |
| `onech.aiapps.feedback` | record(trace\_id, signal, ...), candidates(), calibrate() | User feedback, golden-set candidates, judge calibration |
| `onech.aiapps.config` | `OnechContext`, `load()`, the `onech.yaml` pydantic model (`extra="forbid"`), JSON Schema export, runtime config (draft, test, publish) | Config validation; versioned tenant config |
| `onech.aiapps.tenancy` | registry(), onboard(tenant), resolve(principal) (Entra group to tenant; Graph lookup on group overage) | Tenancy modes, audited tenant onboarding |

`@onech/aiapps`: thin TypeScript runtime for Node Lambdas and TypeScript apps (most real builds are 71–100% TypeScript). It covers config, llm, db tenant scope, storage, hitl, jobs and feedback.record, implements the same contracts and passes the same contract suites as the Python runtime.

CDK constructs: built in Python in Phase 1 with jsii-safe construct signatures (flat typed props, primitives/CDK interfaces only — no Pydantic models or `*args/**kwargs`) over the IDP Accelerator and FAST, and ported to TypeScript + jsii in Phase 3 (`@onech/aiapps-cdk` on npm, `onech-aiapps-cdk` on PyPI), cdk-nag clean. Solution, Network, Auth (Cognito native or federated, or Entra direct; covers both login features), Api, ChatEdge (/session, WAF, CloudFront widget), Database, Site (built in CI, served from S3 through CloudFront OAC), IngestBucket, Workflow (finite Step Functions DAG over `StepEnvelope`, plus Fargate or AWS Batch for long runs), ErpConnector, Agent, Knowledge, Guardrail, DataPipeline, OntologyStore, Feedback, Observability, and ControlPlane (pooled default).

Solution is the one construct a customer stack instantiates: `Solution.from_config_file(self, "acme", path="onech.yaml")` (or `Solution(self, "acme", config=...)` for multi-stack apps and tests, avoiding hidden filesystem I/O in `__init__`). It validates `onech.yaml` against the generated JSON Schema in `contracts/`, applies the profile, tenancy mode and `environments:` overlay, and wires only the constructs whose capabilities are activated in `deps.json`. Every construct exposes readonly child properties (`solution.api`, `solution.database`, etc.), `grant_*` methods for customer escape-hatch code, and standard `cdk.Tags.of(solution)` (`onech:customer`, `onech:env`, `onech:sdk-version`). Network routes egress as `network.egress` says: `customer_inspection_vpc | network_firewall | nat`. Resource names are deterministic (customer, app, environment, purpose); data stores never get random names, so a redeploy can't orphan data.

`@onech/aiapps-ui`: npm package. `shadcn/ui` + Radix + Hexel beveled composites (see `docs/ux-spec.md`) for back-office screens: app layout, records table with filters and export, split-screen HITL review editor with source preview, KPI tiles, admin pages, a cost and usage dashboard (per task and per tenant), and an audit viewer. Bring your own UI is supported over the same API; the SDK feedback report then records `ui: byo`. Plus `@onech/aiapps-chat-widget`, the fifth package: the white-labeled Vercel AI SDK (`@ai-sdk/react` + AI Elements) chat widget for customer-facing chat (Recipe 1).

Recipes (Copier templates): `doc-ai-erp` in Phase 1; `website-chatbot`, `data-chat`, `rag-helpdesk` in Phase 2; then `reconcile`, `kyc`, `sap-agent` in Phase 3. `reconcile` matches document sets with exact (code) and semantic (LLM) comparators and returns a `MatchResult` (see Stage 4).

## Configuration

One `onech.yaml` per customer, the umbrella config shared by all onech SDKs; this SDK reads its `aiapps:` section. The language-neutral JSON Schema in `contracts/onech.schema.json` is the single source of truth: `onech.aiapps.config` generates its strict pydantic model (`extra="forbid"`) from it, and `onech-aiapps-cdk` validates against that same JSON Schema (so Python runtime and TypeScript/jsii CDK cannot drift). A profile sets defaults; `environments:` overlays deep-merge on top and are re-validated against `policy.yaml` so an overlay can never weaken a policy invariant; invalid combinations fail at load and at `cdk synth`.

```yaml
version: 1
sdk_version: ">=0.1.0,<0.2.0"
customer: acme
account_id: "123456789012"
aiapps:
  profile: standard            # standard | budget | strict
  hardened: false              # overlay on strict only
  region: ap-southeast-1       # default; validated against regions/<region>.json
  tenancy:
    mode: pooled               # pooled (default) | multi_company | single
    tenants: registry          # runtime tenant registry in the DB; onboarding audited
    group_map: entra           # Entra group -> tenant; Graph lookup on group overage
    roles: [platform_admin, tenant_admin, operator]
    byoa: false                # pooled only: true puts a tenant's data plane in its own account
  llm:
    inference: global          # global (standard, budget) | geo (apac. / us. profiles) | in_region (strict)
    sensitive: in_region       # finance or PII profiles; changed only where policy.yaml allows
    models:                    # task -> model, each with a cost budget
      extract: {id: apac.amazon.nova-pro-v1:0, budget_usd_per_unit: 0.01}   # APAC geo profile, not in-region
      chat:    {id: anthropic.claude-sonnet-5, budget_usd_per_unit: 0.02}
      judge:   {id: apac.amazon.nova-pro-v1:0}   # a different family from chat; APAC geo
    budgets: {per_tenant_usd_month: 500, max_usd_per_run: 1.00, max_usd_per_session: 0.50}
    quota: {enforce: server, tag: tenant_id}
  auth:
    mode: cognito_federated    # cognito_native | cognito_federated | oidc_direct_api (Entra direct, PKCE) | m2m; default cognito_native unless requirements name an IdP
    idp: {type: oidc, issuer: "https://login.microsoftonline.com/<tenant>/v2.0"}
    role_claim: roles          # Entra app roles; missing claim = deny
    group_claim: groups        # supported alongside app roles
    role_map: {Onech.Admin: admin, Onech.Reviewer: reviewer}
    mfa: required
  db: {engine: aurora_pg_serverless_v2, min_acu: 0.5, max_acu: 4, proxy: false}
  storage: {kms_key_arn: "arn:aws:kms:ap-southeast-1:123456789012:key/..."}
  knowledge:
    vectors: s3_vectors
    embed: cohere.embed-multilingual-v3   # fixed per KB
    sources: [s3, web_crawler]
  guardrails: {tier: standard}   # standard: 60+ languages via apac.guardrail.v1:0 (geo) | classic: EN/FR/ES only, in-region
  docai: {engine: textract, preprocess: [rotate, tiff, zip], field_threshold: 0.9}   # textract | vision_llm; vision_llm is the default for th/vi/ms/id/tl, handwriting and non-English expense; types are runtime config
  voice: {languages: [en, tl], pii_redaction: true}   # [voice] extra; Transcribe redacts en only, tl through the SDK custom recogniser
  hitl: {review: required, quorum: 1}   # required | exceptions_only | none; proposer never approves
  jobs: {timeout_minutes: 60, max_steps: 10, max_hops: 10, max_retries: 2}
  sap: {kind: s4_odata, write_mode: post, base_url_secret: "arn:aws:secretsmanager:ap-southeast-1:123456789012:secret:onech/sap", idempotency: document_id}   # ecc_btp_proxy | s4_odata | b1; prefill | post
  evals:
    golden: evals/acme.golden.yaml
    tier: production           # poc | production
    owner: "ap.lead@acme.com"  # owns prompt accuracy
    cadence: monthly           # weekly | monthly (scheduled production shadow replay)
    chat_items_per_language: 100
    docai_documents: 100
    gates:                     # per deal, never below the SDK floor; values below are the defaults
      chat:      {unit: item, pass_rate: 0.9}
      docai:     {unit: field, accuracy: 0.95, milestones: [{value: 0.70, by: 2027-01-15}, {value: 0.90, by: 2027-02-15}]}
      reconcile: {unit: set, false_match: 0}
  runtime_config: {store: db, publish_gate: evals.run_eval}
  kpi: [deflection_rate, straight_through_rate]
  feedback: {comments: true, retention_days: 90}
  network: {egress: network_firewall}   # customer_inspection_vpc | network_firewall | nat
  observability: {log_retention_days: 90, pii: redact}
  data: {sources: sources.yaml}
  ontology: {path: ontology.yaml, version: 3, hash: "sha256:..."}
  apps:
    - {recipe: doc-ai-erp, target: sap_s4_odata, review: required}
  environments:                # deep-merged overlays; re-validated against policy.yaml
    dev:  {db: {min_acu: 0}}
    prod: {db: {max_acu: 8}, change_control: required}
```

Residency exception: all resources and stored data stay in the configured region (default ap-southeast-1). On the standard profile, and on budget unless stated otherwise, the default chat model is Claude through global cross-region inference. That is an explicit, documented exception: compose records it in `composition.md` and the customer accepts it at compose time. strict keeps Claude Sonnet 5 in-region (`anthropic.claude-sonnet-5`; preflight confirms it with ListInferenceProfiles on first use). Nova is not in-region in Singapore, so the strict judge (Nova Pro, `apac.amazon.nova-pro-v1:0`) and Standard-tier Guardrails (`apac.guardrail.v1:0`) run through the APAC geo profile only when `policy.yaml` `geo_allowed` lists them, and `composition.md` records it. Without that allowance, strict has no geo judge and uses Classic-tier Guardrails (EN/FR/ES only), and `composition.md` states the gap.

Geo inference (`inference: geo`, the `apac.` or `us.` profiles) keeps processing inside that geography. It is allowed only where policy.yaml `data_residency` covers the geography (for example `apac` for `apac.`), and composition.md records it. Profiles that handle finance or PII data default to in-region unless policy.yaml allows otherwise. The model resolver enforces these rules on every call at runtime, not only at synth.

**Models in ap-southeast-1 (verified 22 Nov 2026).**

| Model | ID from Singapore | Route |
| --- | --- | --- |
| Claude Sonnet 5 | `anthropic.claude-sonnet-5` (also `global.anthropic.claude-sonnet-5`) | In-region (confirm with ListInferenceProfiles); no APAC geo profile for Claude |
| Claude Haiku 5.5 | `global.` profile only | Global |
| Nova Pro, Nova Lite | `apac.amazon.nova-pro-v1:0`, `apac.amazon.nova-lite-v1:0` | APAC geo, not in-region |
| Nova Premier | Not offered | Not available in Singapore |
| Nova 2 Lite | `global.` profile only | Global |
| Cohere Embed Multilingual v3 | `cohere.embed-multilingual-v3` | In-region |
| Cohere Embed v4 | `global.` profile only | Global |
| Kimi K2.5 | `moonshotai.kimi-k2.5` (Converse) | In-region, signed opt-in only |
| Bedrock Data Automation | `global.data-automation-v1` (opt-in) | Global only; kept out of residency-bound paths |

**Languages (verified 22 Nov 2026).** AWS's managed language services don't cover TH, MS, ID or TL (and Textract has no VI), so the SDK routes around them.

| Service | ASEAN language coverage | SDK default |
| --- | --- | --- |
| Textract | No TH, VI, MS, ID or TL for any feature. Text, tables and layout cover about 40 languages (incl. ZH, JA, KO, HI); forms EN/FR/DE/IT/PT/ES; handwriting, AnalyzeExpense, AnalyzeID and Queries English only | `docai.engine: vision_llm` for TH/VI/MS/ID/TL documents (Latin script too), handwriting and non-English expense; Textract for English and its listed languages |
| Transcribe | th-TH, vi-VN, ms-MY, id-ID, tl-PH batch and streaming in ap-southeast-1; PII redaction only EN/FR/DE/IT/PT/ES; no Call Analytics for these locales | Transcribe for audio; redaction by the SDK custom recogniser |
| Comprehend DetectPiiEntities | English and Spanish only | SDK custom recogniser for every other language |
| Guardrails | Classic tier (default, in-region): content filters, denied topics and contextual grounding EN/FR/ES. Standard tier: 60+ languages incl. TH, MS, ID, TL, VI, through `apac.guardrail.v1:0`. Standard-tier grounding is not in Singapore (Tokyo only), so grounding from Singapore is EN/FR/ES. Sensitive-information filters: 17 languages, Vietnamese the only ASEAN one. Word filters EN/FR/ES | Standard tier where policy allows the geo profile, else Classic; grounding treated as EN/FR/ES only; PII by the SDK pattern pack and custom recogniser |

The SDK splits PII detection into two layers to avoid runtime cycles and Lambda package bloat: (1) a **deterministic zero-spaCy log scrubber** (regex + checksum validators for NRIC/FIN, MyKad, PhilSys, PH TIN, NIK; zero LLM calls) safe for synchronous API/LLM log scrubbing, and (2) an **async LLM-backed recogniser** (plus optional `[pii-nlp]` Presidio extra) for TH, MS, ID and TL documents, data pipelines and voice transcripts, with eval cases per language.

BFSI tenants in SG, MY, ID and PH: global and cross-region inference is off by default, and turning it on needs a documented assessment (see Regulators under Enterprise hardening).

**Tenancy.** `aiapps.tenancy.mode` picks one of three modes. `pooled` (with the shared 1CloudHub `ControlPlane`) is the default; `multi_company` and standalone `single` are opt-in.

| Mode | For | Adds |
| --- | --- | --- |
| `pooled` (default) | 1CloudHub-hosted multi-customer SaaS (or customer BYOA Data Plane) behind a shared `ControlPlane` | Control plane / data plane split (`ControlPlane` construct); `tenant_id` with FORCE RLS on every SDK table (records, audit, prompts, jobs, feedback, KB metadata); S3 prefix per tenant + KMS encryption context; tenant in KB ACL filters; Entra group → tenant map with Graph lookup on group overage; three role levels (`platform_admin`, `tenant_admin`, `operator`); audited runtime tenant registry; metering and per-tenant quotas; `db.tenant_scope`; optional `byoa: true` data plane in the customer's own account. Residency, KMS and evidence rules apply per tenant |
| `multi_company` | Several companies or BUs of one customer in one customer account (opt-in) | Same tenant isolation (`FORCE RLS`, S3 prefix + KMS context, KB ACL filter, Entra group map, three roles, runtime tenant registry) scoped to one customer account without the shared 1CloudHub `ControlPlane` |
| `single` | One dedicated customer AWS account, standalone (opt-in) | No shared `ControlPlane` or multi-tenant RLS overhead beyond the stack above |

The tenant-scope primitive (`db.tenant_scope`) sets the tenant with `SET LOCAL` inside the transaction and denies any query when the tenant is NULL. The app role owns nothing, migrations run under a separate migrator role, and no query runs at pool level. RDS Proxy pins connections that use session state, so measure pinning before enabling the proxy.

**Runtime config.** Anything business users change lives in the database as versioned tenant config with a draft → test → publish lifecycle: prompts, document types and field schemas, SOP and match rules, output templates, and company onboarding. Publishing runs `evals.run_eval` on that tenant's sample set and is blocked below the tenant's gate; every publish is audited. onech.yaml stays the platform config.

**Cost and live AWS pricing.** Budgets are set per task (`llm.models.<task>.budget_usd_per_unit`) and per tenant (`llm.budgets`), replacing the single \$0.01 default. `llm.quota` is enforced server-side, and every usage record carries `tenant_id`. Pricing is kept current from live AWS data rather than a static hardcoded table:

- **Fetch live at run start (`compose`, `preflight`, `experiment run/compare`, `cadence`):** Each workflow run queries the AWS Price List API (`pricing:GetProducts` / Bulk Offer JSON) for activated Bedrock models and AWS services in `aiapps.region`, and stamps the fetched unit rates, `fetched_at` timestamp and content hash directly into `bom.json`, `experiment.json` and `evals/cadence-report.json` so every run stays reproducible.
- **Air-gapped / offline fallback:** Because the AWS Pricing API is hosted in `us-east-1` and `ap-south-1` (not `ap-southeast-1`, and region SCPs deny out-of-region calls), offline PR tests and locked-down VPCs fall back to the versioned snapshot `pricing/<region>.json` (refreshed by `onech aiapps pricing sync` / scheduled CI PR) and record `pricing_source: snapshot_fallback`. Snapshots older than 30 days fail `compose --strict` (preventing stale deal BOMs), but emit a warning / `--allow-stale-pricing` override in `preflight` deploy so region SCPs never block emergency hotfixes or CVE patches.
- **Live inference (Stage 4):** Runtime Lambdas and AgentCore never call the Pricing API on the hot path (no added latency or extra VPC egress). Stage 3 (`preflight` / `deploy`) bakes the live-fetched rates into the deployed config, and the cadenced production loop optionally reconciles estimated spend against actual tagged AWS Cost Explorer spend (`tenant_id`, `app`) to account for customer EDP discounts.


**Supported stacks (each deployed and smoke-tested nightly; anything else needs a signed waiver):**

| Concern | Standard | Budget | Strict / BFSI |
| --- | --- | --- | --- |
| Database | Aurora Serverless v2, 0.5 ACU floor, no RDS Proxy | RDS t4g.small Single-AZ | Aurora Serverless v2 + Multi-AZ reader; Proxy above \~100 connections |
| Models | Claude via global cross-region inference (documented exception, recorded in composition.md); Nova (APAC geo profile) for extraction and judge | Nova Lite/Pro through the APAC geo profile (not in-region); Kimi K2.5 (moonshotai.kimi-k2.5) in-region as signed opt-in | In-region Claude Sonnet 5 only; the Nova Pro judge and Standard-tier Guardrails through the APAC geo profile only if policy.yaml geo\_allowed lists them (recorded in composition.md), else Classic-tier Guardrails (EN/FR/ES) and the gap stated; other models need a signed transfer assessment |
| Auth | Cognito native or federated, or Entra direct (`oidc_direct_api`, PKCE) | Cognito native | Cognito federated or Entra direct, MFA required, IdP MFA claim checked |
| Machine access | Cognito client credentials | Cognito client credentials | Client credentials or IAM SigV4 |
| Knowledge | Bedrock KB on S3 Vectors | Same | Same |
| Agents | Strands on AgentCore Runtime | Same | Same |

**Chinese-origin models** (for example Kimi from Moonshot AI) are opt-in only. They must be listed in `models_signed_opt_in`, and `composition.md` discloses the model's origin to the customer. They are never allowed for BFSI or public-sector tenants: compose exits 10 if one is requested there.

Exception, never a default: a customer-provided database (external, after an `onech aiapps doctor db` preflight and a support carve-out). Entra direct (`oidc_direct_api` with PKCE) is a first-class auth mode, not an exception, and group claims are supported alongside app roles.

**Auth default.** Compose sets `auth.mode: cognito_native` unless requirements gathering supplies the customer's IdP details (Entra ID tenant, Okta or another OIDC or SAML issuer). With those details it picks `cognito_federated`, or `oidc_direct_api` when the customer asks for Entra direct. The back-office app signs in through `aws-amplify/auth` whenever Cognito is in the path.

## Inputs and outputs

The SDK runs in five stages, 0 to 4, plus operate. Each stage takes a fixed set of inputs and produces a fixed set of outputs. Every input is either a versioned file in the customer repo or a reference to an AWS resource (an ARN or an ID). No stage reads anything that isn't listed here, and no stage writes secret values anywhere.

| Stage | Entry point | Inputs | Outputs |
| --- | --- | --- | --- |
| 0 Discover | `onech aiapps discover`, or the fallback ladder | Read-only scan of the customer account; else a customer-run scan, vended account, documents or questionnaire | `environment.yaml` |
| 1 Compose | `onech aiapps compose` | `requirements.yaml`, `environment.yaml`, `policy.yaml`, `customer.json` (requirements.yaml must carry a repo: block); optional `sources.yaml` and `ontology.yaml` | `onech.yaml`, `composition.md`, `bom.json`, `gaps.yaml`, deps.json (what is written depends on the exit code) |
| 2 Generate | `onech aiapps generate --repo <url> [--create]`: Copier (`copier copy recipes/<name>`), once per app | `onech.yaml`, recipe answers, target repo | Customer repo (URL, protections applied, first commit SHA): app code, `infra/app.py`, evals, `AGENTS.md` |
| 3 Build and deploy | Any CI (GitHub Actions or CodePipeline/CodeBuild): `onech aiapps gate` (preflight, dependency tree, ontology compile (when ontology is activated), cdk synth, evals and every other gate), then cdk deploy | `onech.yaml`, `customer.json`, `ontology.yaml` (if present), golden set, AWS context, secret and KMS ARNs | CloudFormation, `nag-report.csv`, `evals/report.json`, `judge_calibration.json`, SBOM and licence report, `ontology.lock.json`, RLS and view migrations, `ontology.osi.yaml` (ontology outputs only when ontology is activated), `outputs.json` |
| 4 Run | Lambda handlers, AgentCore Runtime, Step Functions | API calls, documents, chat messages, review decisions, KB sources, landing batches, feedback | API responses, records, ERP postings (if sap is activated) and exports, cited answers, handoffs, KPIs, traces, audit log, `manifests/{run_id}.json` |
| Operate | `onech aiapps doctor`, nightly evals, `evals.cadence` shadow replay | The deployed stack, feedback events, live AWS Pricing / Cost Explorer | Doctor report, eval drift report, `evals/cadence-report.json`, cost report, `evals/candidates.yaml` |

### Stage 1 inputs: compose

Four files, plus two optional ones: `sources.yaml` (see Data inputs) and `ontology.yaml` (see Ontology). Every field can carry `_source` (one of `interview`, `scan`, `customer_run_scan`, `vended_account`, `documents`, `questionnaire` or `assumed_strict`), so the composition record shows where each fact came from.

**`requirements.yaml`**: from customer interviews. It says what to build.

```yaml
customer: acme
use_cases:
  - recipe: website-chatbot
    audience: public            # public | employees | partners
    languages: [en, ms]
    volume: {sessions_per_month: 20000}
    handoff: chatwoot           # none | email | chatwoot | connect
  - recipe: doc-ai-erp
    documents: [invoice, purchase_order]
    volume: {pages_per_month: 15000}
    target: {system: sap_s4, mode: odata}   # sap_s4 | xlsx | csv | api
    review: required            # required | exceptions_only | none
kpis: [deflection_rate, straight_through_rate]
go_live: 2027-03-01
_source: interview
```

**`target_repo`** (required): a `repo:` block in `requirements.yaml`; its facts can come from `environment.yaml`.

```yaml
repo:
  provider: github            # github | gitlab | bitbucket | codecommit
  url: https://github.com/<org>/<name>
  owner: customer             # customer | 1cloudhub
  visibility: private         # required; public is refused
  default_branch: main
  connection: codeconnections # AWS CodeConnections ARN or GitHub App installation
  ci: codepipeline            # codepipeline | github_actions
  protections: {required_reviews: 1, codeowners: true, signed_commits: optional}
```

**`environment.yaml`**: the output of Stage 0, `onech aiapps discover`. It describes what exists in the customer's AWS account. When the customer denies a scan, the same file is filled by the fallback ladder: a scan the customer runs, a vended account, documents, a questionnaire, or an assumption of the strict profile. Network facts (VPC, subnets, egress path) are never assumed: a missing one becomes a blocking gap in `gaps.yaml`.

```yaml
account_id: "123456789012"
region: ap-southeast-1
network: {vpc_id: vpc-0abc, private_subnets: [subnet-1, subnet-2], egress: network_firewall}
identity: {type: entra_id, protocol: oidc, issuer: "https://login.microsoftonline.com/<tenant>/v2.0", _source: questionnaire}
shared_services: {log_archive_account: "210987654321", kms: customer_managed, security_hub: true}
existing: {postgres: none, erp: sap_s4_2022}
bedrock: {models_enabled: [anthropic.claude-sonnet-5], cross_region_inference: denied}
_source: customer_run_scan
```

**`policy.yaml`**: from the customer's infosec policy. It says what is allowed, and it always wins over `requirements.yaml`.

```yaml
data_residency: region_only           # region_only (data stays in aiapps.region) | apac | any; sg_only = legacy alias of region_only with region ap-southeast-1
cross_region_inference: deny
models_allowed: [anthropic.claude-sonnet-5]
judge_models_allowed: [apac.amazon.nova-pro-v1:0]   # strict: one judge from another family
geo_allowed: [judge, guardrails]   # strict: tasks allowed on the apac. geo profile (Nova Pro judge, Standard-tier Guardrails); recorded in composition.md; omit it and Guardrails fall back to Classic tier (EN/FR/ES)
models_signed_opt_in: []              # in-region models outside the default set, e.g. moonshotai.kimi-k2.5 via Converse in-region
models_with_transfer_assessment: []   # models that route out of region; each needs a signed transfer assessment
cross_border_signoff: [PH, MY, ID]    # example: transfers that need a signed assessment
encryption: {kms: customer_managed}
logging: {pii: redact, retention_days: 90}
support_access: just_in_time
egress: allow_list
identity: {mfa: required, sso: required}
recovery: {rpo_minutes: 15, rto_hours: 4}
```

**`customer.json`**: brand, copy, KB sources and limits. The schema is given in Recipe 1 under Theme config.

Resolution rules: policy beats requirements. A missing environment fact means the strict default, except network facts, which become blocking gaps. What compose writes depends on its exit code:

- `0`: all outputs.
- `11` (gaps found): `onech.yaml` plus a non-empty `gaps.yaml`; the dependency-tree gate blocks generate and deploy until every blocking leaf is verified or waived.
- `10` (policy conflict: a requirement no allowed option can meet): nothing except `composition.md`, which explains the conflict.

Compose never writes an `onech.yaml` on a policy conflict.

Target repo: a missing `repo:` block is a gap in `gaps.yaml` (exit 11). `visibility: public` is a policy conflict (exit 10), because the Nov 2026 stress test found a public internal repo with committed credentials. Compose records the repo `owner` in `composition.md`, tied to the SOW's IP clause.

### Stage 1 outputs: compose

**`onech.yaml`**: the resolved configuration, validated by the pydantic model in `onech.aiapps.config`. The runtime and the CDK both read only this file, plus `customer.json`.

```yaml
version: 1
sdk_version: ">=0.1.0,<0.2.0"
customer: acme
account_id: "123456789012"
aiapps:
  profile: strict
  hardened: true
  region: ap-southeast-1
  llm:
    inference: in_region
    models:
      extract: {id: anthropic.claude-sonnet-5}
      chat:    {id: anthropic.claude-sonnet-5}
      judge:   {id: apac.amazon.nova-pro-v1:0}   # APAC geo, allowed by policy.yaml geo_allowed
    budgets: {per_tenant_usd_month: 500, max_usd_per_run: 1.00, max_usd_per_session: 0.50}
  guardrails: {tier: standard, profile: apac.guardrail.v1:0}   # geo_allowed; otherwise tier: classic (EN/FR/ES)
  auth:
    mode: cognito_federated
    idp: {type: oidc, issuer: "https://login.microsoftonline.com/<tenant>/v2.0"}
  db: {engine: aurora_pg_serverless_v2, min_acu: 0.5, max_acu: 4, proxy: false}
  storage: {kms_key_arn: "arn:aws:kms:ap-southeast-1:123456789012:key/..."}
  knowledge: {vectors: s3_vectors, embed: cohere.embed-multilingual-v3, sources: [s3, web_crawler]}
  jobs: {timeout_minutes: 60, max_steps: 10, max_hops: 10, max_retries: 2}
  network: {egress: network_firewall}
  observability: {log_retention_days: 90, pii: redact}
  apps:
    - {recipe: website-chatbot, handoff: none}   # strict/region_only forbids external SaaS handoff unless covered by a signed transfer assessment
    - {recipe: doc-ai-erp, target: sap_s4_odata, review: required}
_provenance:
  aiapps.llm.inference: {from: "policy.yaml#cross_region_inference"}
  aiapps.llm.models.judge: {from: "policy.yaml#judge_models_allowed"}
  aiapps.guardrails.tier: {from: "policy.yaml#geo_allowed"}
  aiapps.auth.idp.issuer: {from: "environment.yaml#identity", source: questionnaire}
```

**`composition.md`**: the decision record the customer's infosec team signs. It lists every option chosen, the rule that chose it, and the input field and source behind that rule. It also records every exception the customer accepts at compose time, such as global cross-region inference on the standard profile or a strict judge model.

**`bom.json`**: the bill of materials. It lists AWS services, package versions, Bedrock model IDs and a monthly cost range at the stated volumes, priced from the live AWS Price List API (stamping `pricing_source`, `fetched_at` and rate hash; `pricing/<region>.json` fallback when offline). Stage 1 can also emit an **AWS Co-Sell & Funding Pack** (12-month projected ARR for ACE/MAP) from `bom.json`.

**`gaps.yaml`**: open questions, conflicts and assumptions still to confirm. Each one has an owner (customer or 1CloudHub) and blocks deploy, through the dependency-tree gate, until it is verified or waived. It is a view of the unresolved blocking leaves in deps.json, kept under this name for compatibility.

### Dependency tree

As requirements are gathered, `onech aiapps compose` grows a dependency tree (a DAG) in `deps.json`, schema `onech.deps/1`. Node kinds, top to bottom:

1. Requirement
2. Capability (module, construct, recipe, option)
3. Dependency leaves:
   - AWS: service, model access, quota, KMS key, secret ARN, CDK bootstrap, SCP allowance
   - External: IdP, SAP/BTP endpoint, data source, target repo, CI connection
   - Data: golden set, labelled docs, ontology owner
   - Human: decision, approval, SOW clause, residency sign-off

Each leaf carries `id`, `kind`, `phase` (`pre_generate` | `pre_deploy`), `owner` (customer | 1cloudhub, plus role), `status`, `evidence` (preflight check id or document ref), `source` (interview, scan, questionnaire, assumed\_strict), `blocking` (true/false) and a due date. Splitting leaves by `phase` prevents greenfield deadlocks: target repo creation, branch protections and CI connection registration are `pre_deploy` leaves satisfied by `generate --create` rather than blocking it.

Status runs unknown → provided → verified, plus `waived`. A waiver needs a named approver and a reason, and is never allowed for residency, security or hardened controls.

**How the tree is built**

- Incrementally: every edit to `requirements.yaml`, `policy.yaml` or `environment.yaml` re-expands the tree, adding new leaves and dropping ones no longer needed. The capability catalog declares what each capability depends on.
- Preflight checks verify leaves: each check id maps to leaf ids.
- `deps.json` is the source of truth; `gaps.yaml` is only a view of its unresolved blocking leaves, kept under that name for compatibility.

**Nothing without a requirement**

The tree follows the use case, not the catalog. The capability catalog declares each capability's dependencies, and compose activates a capability only when a requirement, a policy rule or an environment fact needs it. A capability that nothing activates adds no nodes, so its leaves are never created.

- **What activation controls:** only activated capabilities contribute leaves, constructs, IAM grants, secrets, network egress, pip/npm extras, preflight checks, tests and gates.
- **Example:** with no SAP requirement there is no ErpConnector, no SAP secret, no BTP or OData egress, no `[sap]` extra, no SAP preflight check and no SAP contract tests. The same holds for voice, docai, chat handoff and every other optional capability.
- **Provenance:** every leaf records `activated_by`, the requirement ids that pulled it in. `onech aiapps deps graph --why <leaf>` prints the path back to the requirement.
- **Orphan check:** a gate fails if anything in `onech.yaml`, `cdk.out`, IAM policies, secrets or installed extras has no path back to a requirement—excluding standard CDK helper resources (`CDKMetadata`, `LogRetention`, `BucketDeployment`) and customer escape-hatch resources explicitly declared under `escape_hatches:` in `onech.yaml` with a requirement ID and reason.
- **Removal:** dropping a requirement prunes its subtree (preserving shared leaves still required by another requirement in a diamond DAG). Generate removes the artefacts through a PR, and deploying the deletion of a data store needs human approval.
- **Test:** a requirement set with no SAP produces zero SAP nodes in `deps.json` and zero SAP resources in `cdk.out`.

**Build rule**

`generate` starts when every `pre_generate` blocking leaf is verified or waived; `deploy` starts only when every `pre_generate` and `pre_deploy` blocking leaf is verified or waived (the tree is complete). Otherwise the CLI exits 11 and lists the next unresolved leaves by owner. A requirement change after the build has started re-opens the affected subtree (and invalidates affected waivers), and deploy is blocked again until that subtree is complete. The dependency-tree gate links to the preflight gate.

**Commands** (respect global `--output human|json`; JSON default when non-TTY)

- `onech aiapps deps status`: completeness %, blocking count by owner and phase.
- `onech aiapps deps next`: the next leaves to resolve, who owns them and how to resolve them.
- `onech aiapps deps graph --format mermaid|json`
- `onech aiapps deps waive <leaf> --by <name> --reason`

**Uses**

- Presales sees a readiness % per deal.
- The customer gets a clear list of what they owe.
- The agent works only on leaves in its scope.

**Outputs**

- `deps.json`, versioned in the target repo.
- A rendered tree in `composition.md`.
- Readiness in the per-release evidence.

### Stage 2: generate

Inputs: `onech.yaml` and the recipe's Copier answers, plus the target repo from the repo: block. Copier reads its defaults from `onech.yaml`, so in practice nothing is retyped.

`onech aiapps generate --repo <url> [--create]` is **idempotent and resumable** across partial failures:

1. Creates the private repo (if `--create` and not yet created), renders Copier into it, adds CODEOWNERS for protected paths (tests, golden sets, CI, `policy.yaml`) and the secret-scan pre-commit.
2. Pushes the initial commit to `default_branch` *before* enabling required-review branch protections (so the bootstrap push is never self-blocked).
3. Applies branch protection and registers the CI connection (skipping steps already completed on retry), marking those `pre_deploy` leaves verified.

Generate uses a token or GitHub App with only the scopes it needs, and never stores credentials in the repo. The agentic pipeline's build agent gets write access through a PR only, never admin.

Outputs: the customer repo. It contains the recipe's app code, `infra/app.py` with one `Solution.from_config_file(...)`, a starter `evals/<customer>.golden.yaml`, CI config, `AGENTS.md`, and `.copier-answers.yml` (or per-app `.copier-answers.<app>.yml` when `onech.yaml` lists multiple apps, so `copier update` never clobbers sibling apps).

Generate also returns the repo URL, the protections applied and the first commit SHA. `outputs.json` carries them as `repo_url` and `repo_commit`.

### Stage 3: build and deploy

Step 0: `onech aiapps preflight` checks the target account before `cdk synth` (see Preflight below). Any fail stops the build.

| Input | Form | Rule |
| --- | --- | --- |
| `onech.yaml`, `customer.json` | Files in the repo | Validated at load and again at `cdk synth` |
| Golden set | `evals/<customer>.golden.yaml` (question, expected source URLs or field values) | POC/pilot: at least 20 chat items per language or 30 labelled documents, reported but not gating. Production: at least 100 chat items per language, 100 labelled documents or lines for doc AI, or 50 document sets for reconcile, each run K ≥ 3 times. Each set declares its evaluation unit (field, line, document or set) and its languages, per recipe (ZH added where needed) |
| AWS context | Account ID and region from `onech.yaml` | Default region is `ap-southeast-1`; synth refuses a region that lacks any service or model the stack needs |
| Secrets | Secrets Manager ARNs only | The value of a secret in any file fails CI |
| Keys | KMS key ARNs (customer-managed when hardened) | Required when `hardened: true` |
| Identity | IdP issuer URL or SAML metadata URL | Fetched at deploy, never copied into the repo |
| Deploy role | IAM role ARN in the customer account | Just-in-time session; no standing access |

Outputs:

- `cdk.out/`: CloudFormation templates, one stack set per customer.
- `nag-report.csv`: any cdk-nag or cfn-guard error without a written suppression reason fails the build.
- evals/report.json: score per gate, a pass or fail for each item, the evaluation unit, model ID and prompt version. Each gate is set per deal at or above the SDK floor, with optional dated milestones (for example 70% → 90% → target), and `evals.owner` names who owns prompt accuracy. Defaults: chat pass rate ≥ 90% and doc-AI field accuracy ≥ 95%, judged on the 95% CI lower bound of a production-tier set (POC/pilot sets report only). Below the current milestone, the build fails.
- `judge_calibration.json`: TPR, TNR and kappa for each judge and version; the eval gate trusts a judge only above its thresholds (see Human feedback).
- `ontology.lock.json`, the RLS and view migrations, and `ontology.osi.yaml`: from `onech aiapps ontology compile` (see Ontology), only when ontology is activated.
- sbom.cdx.json and licences.csv: the licence gate fails on any copyleft or unknown licence in what is shipped. Every vendored Lambda layer and asset zip gets its own SBOM scan, because licence metadata may be stripped. Exceptions: LGPL that is unmodified, dynamically linked and listed in licences.csv (psycopg 3; psycopg2 only under the same terms), MPL-2.0 for unmodified files, and HPND.
- `outputs.json`: stack outputs, the single handover for the customer and for the runbook. Keys appear only for activated capabilities.

```json
{
  "site_url": "https://ops.acme.com",
  "api_url": "https://api.acme.com/v1",
  "widget_src": "https://chat.acme.com/aiapps-chat.js",
  "user_pool_id": "ap-southeast-1_AbC123",
  "kb_id": "KB12345678",
  "agent_runtime_arn": "arn:aws:bedrock-agentcore:ap-southeast-1:...:runtime/acme-chat",
  "review_state_machine_arn": "arn:aws:states:ap-southeast-1:...:stateMachine/acme-review",
  "dashboard_url": "https://ap-southeast-1.console.aws.amazon.com/cloudwatch/...",
  "repo_url": "https://github.com/acme/acme-aiapps",
  "repo_commit": "3f9c2e1"
}
```

### Preflight

`onech aiapps preflight` runs before every `cdk synth` or deploy, and inside `onech aiapps gate`. A coding agent can also run it on its own. By default it is **strictly read-only**: it never writes cloud resources and never reads secret values. Only checks for activated capabilities run: no SAP requirement, no SAP host probe.

Each check returns ok, warn or fail, with a remediation:

1. **Identity:** the deploy role can be assumed (STS), matches the expected `account_id` and `region` in `onech.yaml`, is short-lived, and has sufficient remaining session TTL (warn < 15 min, fail < 5 min before deploy).
2. **Region and services:** every service and model the stack needs is live in `aiapps.region`, comparing `regions/<region>.json` with the live APIs. Bedrock model access is granted for each configured model, checked with a tiny Converse ping (a few tokens, cost-capped).
3. **Quotas:** Bedrock TPM/RPM, Textract TPS, Lambda concurrency, AgentCore and Aurora limits (each only for activated capabilities and the configured db.engine) against the volumes in `requirements.yaml`. Warn if headroom is under 30%.
4. **Account guardrails:** CDK bootstrap present; SCPs and the permission boundary don't block what the stack needs (IAM policy simulator); AWS Budgets action present.
5. **Keys and secrets:** each KMS key exists and its grants allow use (DescribeKey, grants); each Secrets Manager ARN exists and can be described, but the value is never read.
6. **Identity provider:** OIDC discovery and JWKS reachable; SAML metadata URL; Cognito domain available (only when Cognito auth is used).
7. **Network, from inside the VPC (opt-in `--probe-vpc`, deploy/CI role only):**
   - Runs only when `--probe-vpc` is passed by the deploy/CI role (never by read-only coding agents) and when the target private subnets already exist (skipped with a `warn` on greenfield accounts before initial VPC deploy; runs as a post-VPC-deploy smoke step inside `onech aiapps doctor`).
   - Deploys a unique, TTL-tagged short-lived probe stack (`onech-probe-<run_id>`) and registers `SIGINT`/`SIGTERM`/`atexit` teardown handlers so interrupted runs clean up cleanly.
   - Checks DNS and TLS reachability to the IdP JWKS, SAP host (if sap is activated), Databricks PrivateLink endpoint (if databricks is activated), configured package mirror, Bedrock, VPC endpoints and egress allow-list.

   Laptop connectivity proves nothing about the VPC.
8. **Repo and supply chain (`pre_deploy` checks; skipped when `--phase pre_generate`):**
   - the target repo is reachable with the scoped credential;
   - the repo is private, with protections set;
   - the configured package mirror (1CloudHub internal mirror during delivery, or customer-owned mirror / public PyPI after handover, with zero post-handover dependency on any 1CloudHub-only registry) is reachable and pinned versions resolve;
   - the CI connection (CodeConnections or GitHub App) is healthy.
9. **Data sources:** each `sources.yaml` connection is reachable; when `databricks` is activated, executes a 1-row live read against the target Unity Catalog table via the in-VPC probe Lambda to verify PrivateLink, S3 VPC endpoint bucket policy, and OAuth M2M end-to-end. The `doctor db` preflight is folded in here.
10. **Cost:** fetches live AWS Price List API rates for `aiapps.region` (falling back to `pricing/<region>.json` when offline or blocked by a region SCP, warning if older than 30 days with `--allow-stale-pricing` override on deploy so emergency hotfixes never deadlock), checks the projected monthly cost against the budget in `onech.yaml`, and bakes the rates into Stage 4 config.

Each check id maps to leaf ids in `deps.json`, so a passing check verifies its leaves.

**Outputs**

- `preflight.json`: `schema_version`, and per check its status, latency, remediation and docs link.
- Exit codes: 0 all ok; 6 any fail; 5 transient or retryable.
- Warnings don't block unless `--strict`. The hardened overlay always runs with `--strict`.

**Fallback modes**

- Failing checks feed `gaps.yaml` items (unresolved leaves in `deps.json`).
- For customers who deny a scan, preflight runs as a customer-run script (CloudShell) that returns `preflight.json` only: the same fallback ladder as discover.

### Stage 4: run (module contracts)

| Module | Takes | Returns |
| --- | --- | --- |
| `api` | HTTPS request with a bearer JWT | JSON body, or an RFC 7807 problem; each response has an `x-request-id` |
| `auth` | ID or access token (Cognito or the customer's OIDC) | `Principal(user_id, roles, groups, auth_source)` |
| `db` | Repository calls, typed with pydantic | Typed rows; numbered migrations and seeds applied at deploy, each with a rollback |
| `storage` | Upload request or S3 event | Presigned URL; KMS-encrypted object with metadata |
| `llm` | Prompt ID and version, variables, model alias | Text or structured output, token usage tagged with tenant\_id, cost, guardrail verdict; refused when over quota or when the resolved model breaks residency |
| `jobs` | `StepEnvelope[T]` + `ExecutionLimits` (inline `< 32 KB` or S3 `ArtifactRef` claim-check) | `StepEnvelope[Out]`, job ID, status, result location, audit lineage; aborts on `MaxHopsExceededError` / `LoopDetectedError` / `QuotaExceededError` / `DeadlineExceededError` |
| `hitl` | Review task: record or pipeline output plus fields with confidence; approvals take a quorum, and the proposer never approves | Decision (`approve`, `edit` or `reject`), the edited values, reviewer, time |
| `docai` | PDF, TIFF, image, Office file, ZIP bundle or Excel/CSV rows; a document set across files; audio with \[voice\] | `ExtractionResult` (below); a transcript with \[voice\] |
| `agents` | AG-UI `RunAgentInput` (thread ID, messages, state) | AG-UI event stream, citations, an optional `handoff` event |
| `sap` | read\_po() and lookup reads; a posting request built from an approved record | PO and master data; the SAP document number (post) or a parked document for a user to confirm (prefill); or a typed error with the SAP message |
| reconcile | A document set, selection criteria and match rules (runtime config) | MatchResult (below) |
| `kpi` | Domain events | CloudWatch EMF metrics and KPI tile data |
| `evals` | Golden set, or a tenant's sample set at publish | `report.json` |

**`StepEnvelope[T]` and bounded pipelines (`contracts/step.schema.json`)**: the composable contract for multi-step AI/ML daisy chains (for example `OCR (docai) → forecast (custom Python/SageMaker via @jobs.step) → insight (llm) → hitl / export`). Every step accepts and returns `StepEnvelope[T]`, carrying `ctx` (`run_id`, `step_id`, `tenant_id`, `trace_id`, `causation_id`, `hop_count`, `budget_remaining_usd`, `deadline_epoch_s`, `parent_hashes`), either inline `payload` (`< 32 KB`, avoiding Step Functions' 256 KB state limit) or an S3 claim-check `ArtifactRef(bucket, key, sha256, content_type, size_bytes)`, and `usage`. `@jobs.step` enforces schema validation, `tenant_id`/`trace_id` propagation, pre-call budget/deadline/kill-switch checks, `hop_count <= max_hops`, and `(step_id, input_sha256)` loop-hash detection (halting non-retryably with `LoopDetectedError` to a DLQ/`hitl` queue).

**`ExtractionResult`**: the contract between `docai`, `hitl` and the ERP adapters (and usable as `T` inside `StepEnvelope[ExtractionResult]`).

```json
{
  "document_id": "doc_01JD...",
  "tenant_id": "t_acme_sg",
  "set_id": "set_01JD...",
  "type": "invoice",
  "type_confidence": 0.98,
  "engine": "textract",
  "pages": [1, 2],
  "fields": {
    "invoice_number": {"value": "INV-20931", "confidence": 0.99, "page": 1, "bbox": [0.61, 0.08, 0.83, 0.11]},
    "total": {"minor": 1284000, "currency": "SGD", "confidence": 0.87, "page": 2}
  },
  "line_items": [{"description": "...", "qty": 4, "unit_price": {"minor": 321000, "currency": "SGD"}}],
  "validation": [{"rule": "total_equals_sum_of_lines", "passed": true}],
  "route": "review",
  "model": {"id": "anthropic.claude-sonnet-5", "prompt": "extract-invoice@7"}
}
```

`route` is `auto` when every field is above its threshold and every validation passes. Otherwise it is `review`.

Money is always integer minor units with a currency, encoded and decoded through one codec in the runtime (handling both 2-decimal currencies such as SGD/MYR/PHP/THB and 0-decimal currencies such as IDR/VND/JPY).

MatchResult: the reconcile recipe's contract. Exact comparators are code; semantic comparators call llm and carry a confidence. N-way consolidation merges a set before matching, and output is written to the customer's template. Long runs go to Fargate or AWS Batch inside Workflow.

```json
{
  "set_id": "set_01JD...",
  "tenant_id": "t_acme_sg",
  "document_ids": ["doc_01JD...", "doc_01JE...", "doc_01JF..."],
  "rules": [
    {"rule": "po_number_equal", "comparator": "exact", "passed": true},
    {"rule": "description_matches", "comparator": "semantic", "passed": false, "confidence": 0.71}
  ],
  "exceptions": [{"rule": "description_matches", "sop_clause": "SOP-AP-4.2", "detail": "..."}],
  "route": "review"
}
```

**Agent authority & loop bounds** (all profiles, checked at synth):

- Every tool declares its effect: `read`, `write` or `outbound`. An undeclared tool fails synth.
- The agent that admits untrusted content (documents, web pages, emails, comments) holds no `write` or `outbound` tools; downstream compute tools consume only schema-validated typed data across a deterministic sanitization boundary (for example `ExtractionResult` or a validated `StepEnvelope`).
- No path runs from untrusted input to an outbound action without a human evidence step in `hitl`.
- Agents hold no roles of their own; tools act with the calling principal's permissions.
- Every `Agent` declares hard `max_turns` (default `5`), `max_tool_calls_per_turn` (default `3`), and `max_usd_per_session`, and aborts on repeated `(tool_name, args_hash)` with `LoopDetectedError`.
- Autonomy (for example `review: exceptions_only`) is recommended from measured accuracy and override rates, never applied automatically.

**Chat answer**: the last state of an AG-UI run, which is also what is logged.

```json
{
  "thread_id": "th_...",
  "trace_id": "tr_...",
  "answer": "You can return items within 30 days...",
  "citations": [{"title": "Returns policy", "url": "https://acme.com/returns", "chunk_id": "..."}],
  "grounded": true,
  "handoff": null,
  "usage": {"input_tokens": 1840, "output_tokens": 212}
}
```

Business outputs go to the target that `onech.yaml` names: an SAP prefill or posting if `sap` is activated (per `sap.kind` and `write_mode`), an `.xlsx` that conforms to the customer's template or a CSV file in the export bucket, or a webhook to the customer's API. Each is written only from an approved record (or validated bounded pipeline output), and each write is idempotent on `idempotency_key` (`document_id`, `set_id`, or `run_id`).

**Operational outputs**, all inside the customer account:

- CloudWatch logs with PII redacted, kept per observability.log\_retention\_days (default 90).
- GenAI traces, each with the `trace_id` that feedback and evals refer to.
- A KPI dashboard.
- An audit table in Postgres recording who approved what and which model and prompt produced it.
- `manifests/{run_id}.json` for every data run (see Data outputs).
- `evals/candidates.yaml` from feedback, promoted to golden sets only by PR (see Human feedback).

### State and drift contract (`onech.state/1`)

The SDK does **not** invent a custom DSL or syntax. It enforces a strict two-tier split:

- **Standard YAML** (validated by strict JSON Schemas in `contracts/`, comments preserved): human- and UI-authored **desired intent** (`requirements.yaml`, `policy.yaml`, `sources.yaml`, `ontology.yaml`, `onech.yaml`).
- **Canonical JSON (`onech.<kind>/1`)** (sorted keys, UTF-8, deterministic SHA-256 `content_hash`, never hand-edited): machine-generated **compiled DAG, observed state and drift** (`deps.json`, `state.json`, `preflight.json`, `bom.json`, `experiment.json`).

`state.json` (schema `onech.state/1`, validated in `contracts/`) unifies all five drift dimensions — **infra**, **requirement**, **schema**, **quality** and **cost** — into one auditable envelope written by `discover`, `compose`, `preflight`, `deploy`, `doctor` and `evals.cadence`:

```json
{
  "schema": "onech.state/1",
  "customer": "acme",
  "environment": "prod",
  "git_sha": "3f9c2e1",
  "captured_at": "2026-11-28T22:00:00Z",
  "content_hash": "sha256:...",
  "desired_ref": { "onech_yaml_sha256": "...", "deps_json_sha256": "..." },
  "observed": {
    "account":  { "source": "customer_run_scan", "vpc_id": "vpc-0abc", "egress": "network_firewall" },
    "stack":    { "outputs_hash": "...", "sdk_version": "0.1.0", "models": ["anthropic.claude-sonnet-5"] },
    "pricing":  { "source": "live", "fetched_at": "2026-11-28T21:55:00Z", "hash": "sha256:..." },
    "schemas":  { "ontology_lock_hash": "...", "db_migration": "0014" },
    "quality":  { "last_cadence_run": "2026-11-28", "docai_ci95_low": 0.962, "cost_usd_per_case": 0.008 }
  },
  "drift": [
    {
      "kind": "infra",
      "path": "aiapps.network.egress",
      "severity": "blocking",
      "desired": "network_firewall",
      "observed": "nat",
      "detected_by": "preflight.network",
      "owner": "customer",
      "remediation": "Restore Network Firewall route on private subnets"
    }
  ]
}
```

| Drift `kind` | Compared against | Detected by |
| --- | --- | --- |
| `infra` | Live AWS account (VPC, KMS, Bedrock access, CloudFormation) vs. `onech.yaml` / `outputs.json` | `preflight`, `doctor` |
| `requirement` | Edited `requirements.yaml` / `policy.yaml` vs. verified `deps.json` leaves | `compose` |
| `schema` | Live Postgres `information_schema` or Databricks Unity Catalog vs. `ontology.lock.json` | `ontology` drift check |
| `quality` | Live production `trace_snapshot` accuracy vs. golden-set baseline | `evals.cadence` |
| `cost` | Live AWS Price List API / Cost Explorer spend vs. `bom.json` and `llm.budgets` | `preflight`, `evals.cadence` |

### What the SDK never outputs

- Customer data outside the configured region (default ap-southeast-1), except model inference under a recorded exception (global on the standard profile, geo where policy allows it) or where policy.yaml allows it with a signed transfer assessment.
- One tenant's data inside another tenant's scope, in any mode.
- Secret values, in any file, log or stack output.
- Automatic telemetry to 1CloudHub, ever. A customer may opt in to sending a human-reviewed SDK feedback report (see SDK feedback loop). Support reads the customer account only in just-in-time sessions.

## Data and ontology

Two runtime modules cover this: `onech.aiapps.data` and `onech.aiapps.ontology`. They come with two CDK constructs, `DataPipeline` and `OntologyStore`, which `Solution` adds only when a requirement activates the data or ontology capability (shown as the `data:` and `ontology:` sections of `onech.yaml`). A green team and a red team reviewed the design, and one boundary came out of it: the SDK owns everything from the landing zone inward. Extraction from source systems stays with managed services or the customer's own ETL.

**Scope**

| In the SDK | Outside the SDK |
| --- | --- |
| Landing contract (S3 layout + manifest JSON Schema) | Source connectors for SAP RFC/ODP, Salesforce, Oracle/SQL Server CDC |
| Parse, chunk, PII-redact, dedupe, quality checks, embed | Scheduling and orchestration of the customer's upstream ETL |
| Landing into Postgres (`raw_`, `stg_`, `core_`), S3 `curated/` and the Bedrock KB | SAP licensing, which the customer owns in the SOW |
| Lineage IDs and `delete_subject()` across every store |  |
| Ontology schema, linter, drift check, compiler, golden-query evals |  |
| Optional `[connectors]` extra built on dlt: SQL by cursor, REST, SFTP/CSV/Excel, SharePoint, Drive and Databricks (SQL Warehouse / Delta Sharing) to S3 or Postgres | Databricks workspace licensing and Unity Catalog administration |

Extraction paths in order of preference:

1. The customer's existing ETL (Informatica, ADF, Talend, Fivetran, or Databricks Workflows writing directly to the S3 landing contract).
2. AWS managed services and open sharing: DMS Serverless for log-based CDC, run by the customer's DBA; AppFlow for Salesforce and SaaS (its SharePoint Online connector is current, with no deprecation, verified 22 Nov 2026); Glue zero-ETL for SAP, which reads ODP via OData (not RFC): SAP OData V2 through Gateway (ODP\_SAP, ODP\_CDS, SLT and non-ODP OData), NetWeaver 7.50 SP02 or later (AWS doesn't cite SAP Note 3255746; that this path complies with it is our inference, not AWS-attested); and **Databricks Delta Sharing** (open Apache-2.0 protocol) for zero-copy reads from Unity Catalog tables in the same AWS region.
3. The dlt extra (including the **Databricks SQL Warehouse** connector via Apache-2.0 `databricks-sql-connector`), only where neither of those exists.

SAP is reached through `sap.kind`: `ecc_btp_proxy` (ECC behind the customer's BTP, writing to Z tables), `s4_odata` or `b1`. `write_mode` is `prefill` (a parked document a user confirms in SAP) or `post`. The contract covers `read_po()` and lookup reads as well as writes. ODP-RFC extraction is not supported, per SAP Note 3255746. ABAP and BTP work stays customer or SAP-team scope, is called out in the SOW, and is outside SDK savings.

**Databricks connector (`kind: databricks`).** Activated only when `sources.yaml` (or a recipe) names a Databricks source or sink — zero Databricks dependencies, secrets or egress exist otherwise. Supports reading Unity Catalog tables/views via `via: delta_sharing` (preferred for non-hardened accounts) or `via: dlt` (`databricks-sql-connector` over Databricks SQL Warehouse), and landing curated outputs back to customer-managed S3/Delta paths. Auth uses an OAuth M2M service principal stored as a Secrets Manager ARN (never inline PATs). The customer's Databricks workspace must be in `aiapps.region` (over AWS PrivateLink when `hardened: true`), verified by a 1-row in-VPC Unity Catalog read in `preflight` Check 9; because Delta Sharing reads Parquet via pre-signed S3 URLs that can fail under restricted `hardened: true` egress or lack native OAuth M2M in the open-source client, `strict`/`hardened` profiles default to `databricks-sql-connector` over PrivateLink whenever Delta Sharing fails Check 9. Foundation models and embeddings remain exclusively on **AWS Bedrock**.

Since 30 Sep 2026, Bedrock customer-managed knowledge bases can no longer add SharePoint, Salesforce or Confluence connectors, and Managed KB has not launched in ap-southeast-1. `Knowledge` uses the S3 and Web Crawler data sources only. Web-crawled content is public and is not PII-redacted; SaaS sources land in S3 first.

### Data inputs

`sources.yaml` is an optional input to compose. Secrets are referenced, never written inline.

```yaml
sources:
  - id: sap_invoices
    kind: sap_odata          # landing | s3 | sql | sap_odata | databricks | sharepoint | gdrive | rest | sftp
    via: dlt                 # customer_etl | dms | appflow | delta_sharing | dlt
    connection: "arn:aws:secretsmanager:ap-southeast-1:123456789012:secret:onech/sap"
    entity_set: A_BillingDocument
    mode: incremental        # batch | incremental | cdc | event
    cursor: LastChangeDateTime
    schedule: rate(1 hour)
    process: [normalise, dedupe, pii_redact, quality]
    land: {postgres: core.invoice, s3: curated/invoices}
    maps_to: Invoice
  - id: lakehouse_orders
    kind: databricks
    via: delta_sharing       # delta_sharing | dlt (SQL Warehouse)
    connection: secret://onech/databricks_oauth
    table: prod_catalog.finance.orders
    mode: incremental
    cursor: updated_at
    process: [normalise, dedupe, pii_redact, quality]
    land: {postgres: core.order, s3: curated/orders}
    maps_to: Order
  - id: hr_policies
    kind: landing            # files dropped by the customer's ETL
    prefix: landing/hr/
    process: [parse, chunk, pii_redact]
    land: {kb: helpdesk, acl_from: manifest}
```

The landing manifest is required for every batch that arrives through `landing/`:

```json
{"batch_id": "...", "source": "hr_policies", "schema_version": "1.2.0", "files": [{"key": "landing/hr/leave.pdf", "sha256": "...", "acl_groups": ["all_staff"], "lang": "en", "subject_ids": []}]}
```

### Data outputs

- **Per run:** `manifests/{run_id}.json` plus a row in `onech_data.runs`. It records rows in, rows landed, duplicates, PII redacted, quality results, watermark and lineage. Metrics go to `kpi`.
- **KB chunks:** written with `*.metadata.json` sidecars (`entity`, `source`, `acl_groups`, `lang`, `effective_date`, `lineage_id`). These are the keys the KB metadata filters use.
- **Every row and chunk** carries `lineage_id` and the source `schema_version`.

PII is redacted before chunking and embedding. Comprehend DetectPiiEntities covers English and Spanish only (verified 22 Nov 2026), so it handles English. One SDK PII pattern pack covers NRIC/FIN, MyKad, PhilSys, PH TIN and NIK. Bedrock Guardrails (as custom regex) and data redaction both use it. TH, MS, ID and TL text, and voice transcripts, go through the SDK custom recogniser (Presidio with the pattern pack plus LLM-based detection; see Languages under Configuration), tested per language in evals.

`delete_subject(subject_id)` removes the subject from S3, vectors and Postgres. Locked stores (Object Lock log and audit buckets) can't delete, so it uses envelope-encryption crypto-shredding: subject data is encrypted with a per-subject data encryption key (DEK) wrapped by a domain KMS CMK and stored in a separate, mutable (non-Object-Locked) DEK table. Deleting the DEK row immediately erases the subject within the 72-hour UU PDP SLA (avoiding KMS's 7-day minimum CMK deletion wait and per-subject CMK quota/cost limits). A nightly test proves it end to end against a stated SLA.

### Ontology

One `ontology.yaml` per customer, validated by `ontology.schema.json`. Metrics and relationships follow the shape of OSI 0.1, so `onech aiapps ontology export --osi` works. OSI is not the native format while 0.2 is still a draft.

```yaml
version: 1
namespace: acme.ap                # one namespace and owner per tenant or app
owner: "data.owner@acme.com"      # named customer owner signs changes
max_class_in_prompt: internal     # text-to-SQL result rows above this class never enter a prompt
entities:
  Customer:
    synonyms: [client, pelanggan, suki]
    source: {postgres: core.customer, key: customer_id}
    attributes:
      segment: {type: enum, values: {R: Retail, W: Wholesale}, classification: internal}
      phone:   {type: string, classification: pii}
    ai_context: "One row per legal entity, not per store."
relationships:
  - {from: Invoice.customer_id, to: Customer.customer_id, cardinality: many_to_one}
metrics:
  net_sales: {expr: "sum(amount) - sum(returns)", entity: Invoice, time: invoice_date}
policies:
  - {group: sales_ph, row_filter: "country = 'PH'", mask: [Customer.phone]}
taxonomies:                       # compiled to classify labels and pydantic schemas
  gl_tax_class: {version: 2, jurisdiction: MY, effective_date: 2026-01-01, labels: [exempt, standard, reduced]}
examples:
  - {q: "Net sales last month by segment", sql: "...", status: confirmed}
```

How it is built: `onech aiapps ontology draft` profiles the schemas, mines the interview notes and glossaries, and writes every item as `status: proposed`. The named owner confirms each item through `hitl`. Confirmed golden queries become `evals` cases through a PR that needs CODEOWNERS approval, never a direct write. An accuracy regression fails CI.

How it is enforced: access rules are never enforced in the prompt. `onech aiapps ontology compile` turns `policies` into Postgres row-level security and views, and into KB metadata filters. These are applied using the end user's propagated identity, and the agent connects with a read-only role. `sql_guard` (allowed tables, LIMIT, no DDL) is a second layer only.

Columns the ontology doesn't map are unreadable by default. Each attribute carries a `classification`, and text-to-SQL result rows above `max_class_in_prompt` never enter a prompt. `taxonomies:` are versioned, with a jurisdiction and an effective\_date, and compile to classify labels and pydantic schemas. Each tenant or app has its own ontology namespace and owner.

Outputs of compile:

- `ontology.lock.json`, validated and hashed, and recorded in `onech.yaml` as `ontology: {path, version, hash}`;
- the RLS and view migrations;
- `ontology.osi.yaml`;
- the golden-query eval cases.

Drift: CI compares the ontology's mappings with `information_schema` and the source schema versions, and fails closed on a mismatch.

Runtime calls:

```python
data.run("sap_invoices", mode="incremental")  # -> RunResult
data.lineage(entity="Invoice")
data.delete_subject("cust-8812")
ont = ontology.load()
ont.context_for(question, principal, budget_tokens=2000)  # only the relevant slice
ont.resolve_term("pelanggan")                              # -> Customer
ont.metric("net_sales").sql(grain="month")
ont.kb_filter(principal)
```

Storage is Postgres tables in `onech_ontology.*`, with pgvector on synonyms and examples. Neptune Analytics is used only for deep group structures, and only once evals show a gain. When the customer already runs dbt Semantic Layer or Cube, adapters are used instead.

The evidence for this approach comes from two vendor benchmarks. dbt's semantic layer scored 98–100% against 84–90% for raw text-to-SQL. Cube's semantic document added 17 to 23 points. Both still leave failures, so text-to-SQL stays behind evals and an "I don't know" path.

## Human feedback

`onech.aiapps.feedback` feeds production back into `evals`. A green team and a red team reviewed it against published evidence.

The design follows one rule: **public signals raise alerts; only adjudicated human judgements become labels.** The reason is a known failure. In April 2025, OpenAI rolled back a GPT‑4o update partly because a reward signal from user thumbs weakened its main reward signal and made the model sycophantic. Thumbs are also sparse: roughly 1–5% of users respond (one vendor's figures, unverified), and dissatisfied users respond most.

### Trust tiers

Tiers are enforced in the schema, not by convention.

| Tier | Sources | Can be used for | Never used for |
| --- | --- | --- | --- |
| 1 Signal | Thumbs and reason code; implicit negatives: handoff, regenerate, abandon within 30 s, heavy edit | Routing traces into review; alerts | Labels, judge calibration, prompt or KB changes |
| 2 Label | `hitl` field corrections, once adjudicated; corrections confirmed in SAP (feedback.source: erp\_confirmed) | Golden-set candidates; docai evals | Unreviewed promotion |
| 3 Calibration | Pass/fail plus a written critique from the customer's subject expert | Judge calibration; golden-set candidates | Training or fine-tuning |

Corrections are adjudicated by double-reviewing a sample. Canary documents with known errors are planted to test reviewers, and the rate at which reviewers simply accept the AI output is tracked. A study of 2,784 annotators found that errors needing rule knowledge were caught only 31% of the time.

### Input contract

```python
feedback.record(trace_id, signal, label=None, score=None, reason_code=None,
                comment=None, source="chat_user", correction=None)
```

- `signal`: one of thumbs, field\_correction, escalation, regenerate, copy, abandon, edit or rubric.
- `source`: one of chat\_user, hitl\_reviewer, handoff, sme, implicit, llm\_judge or erp\_confirmed (a correction confirmed in SAP, which counts as a Tier 2 label).
- The call checks that `trace_id` exists and that the actor is allowed to submit for that source.
- Calls are rate-limited and bot-checked per session. The idempotency key is (trace\_id, actor\_hash, signal).
- Comments are redacted with the Bedrock Guardrails sensitive-information filter (Vietnamese is its only ASEAN language) and the SDK custom recogniser for TH, MS, ID and TL before storage.
- Comments are untrusted. Anything that reads them runs with no tools and no write access, and comments never enter judge prompts.
- Comment capture can be turned off per tenant, and is off by default for regulated tenants.

### Storage (Postgres)

- `feedback_event` columns:
  - IDs: `id`, `trace_id`, `span_id`, `session_id`, `response_id`
  - What was given: `source`, `signal`, `tier`, `label` (pass, fail or null), `score`, `reason_code`, `comment_redacted`, `correction_json` (field, before, after)
  - Who and when: `actor_role`, `actor_hash` (never a raw user ID), `created_at`, `expires_at`
- `trace_snapshot` (one row per response): `model_id`, the Prompt Management ARN and version, `kb_chunk_ids[]`, `guardrail_action`, `agent_version`.
- Every judgement is also emitted as the OTel event `gen_ai.evaluation.result`, parented to the span it judges. Note:
  - That convention is still in Development status.
  - OTel has no standard event for user feedback. Ours is a documented local convention.
- Field names mirror LangSmith's feedback format, so data can be exported later.

Privacy: the widget shows a notice and records consent. Indonesia's UU PDP requires explicit, recorded consent and deletion within 72 hours of withdrawal. Malaysia's PDPA (Amendment) 2024 added a DPO, breach notification and data portability from 1 Jun 2025 (verified 22 Nov 2026). Retention is configured per tenant through `expires_at`. Deleting by trace ID or subject cascades into the candidates. Data stays in the configured region and is never pooled across tenants, in any tenancy mode.

### Expert review and judge calibration

- **Sampling:** at least 20–30 transcripts a month per app. Raise it to 60–100 a week for high-volume or regulated apps. The sample is drawn as:
  - 40% stratified random by intent, language (EN, Bahasa, Tagalog) and channel;
  - 30% Tier 1 negatives;
  - 20% traces where judges disagree, or the judge and the user disagree;
  - 10% new clusters.

  The review is optional and nothing in CI depends on it. An alert fires when it lapses.
- **Rubric:** one principal subject expert answers "did it achieve the outcome?" with pass or fail plus a critique. Likert scales are not used. Critiques double as few-shot examples for the judge.
- **Error analysis:** reviewers open-code then axial-code 30 or more traces until no new failure modes appear. Each failure mode becomes one binary judge.
- **Calibration:** about 100 labelled examples per failure mode, with both passes and fails, split into dev and test sets. A judge is trusted in CI only when, on the test set:
  - TPR ≥ 0.85
  - TNR ≥ 0.85
  - Cohen's kappa ≥ 0.6

  These are our thresholds, not an industry standard. If there is a second expert, expert-to-expert kappa sets the ceiling.
- **Judge hygiene:**
  - The judge comes from a different model family than the generator. On strict, the judge is Nova Pro on the APAC geo profile (apac.amazon.nova-pro-v1:0), allowed only when policy.yaml judge\_models\_allowed and geo\_allowed list it, and composition.md records it; without that, strict has no cross-family judge, so in-region Claude Sonnet 5 judges with a separate judge prompt. It is trusted only after passing the human calibration bar (TPR and TNR ≥ 0.85, kappa ≥ 0.6), and composition.md records the same-family risk.
  - Answer positions are swapped and length is controlled.
  - The judge is re-validated on every model or prompt version change, and monthly, because grading criteria drift. Until enough labels exist, the gate uses exact checks.

### Outputs

- `evals/candidates.yaml`: each entry has trace\_id, input, expected outcome or critique, failure\_mode, tier and `proposed_by`. Only Tier 2 and Tier 3 entries are eligible. Each failure cluster is capped so one complaint type can't dominate.
- **Promotion:** a Git PR with a named human `approved_by`, evidence links and the source tier. Promotions are reversible. A frozen held-out set, rotated quarterly, catches overfitting.
- `judge_calibration.json`: for each judge and version, TPR, TNR, kappa, n, confidence interval and date. CI fails if the judge falls below its gate.
- **KPI tiles:** every rate is shown with its n and coverage, and each tile is paired with a counter-metric. There is no CSAT percentage.
  - Negative signals per 1,000 responses, beside thumbs coverage.
  - Handoff rate, beside repeat contacts and escalation complaints.
  - HITL correction rate per field, beside reviewer accept-without-change rate.
  - Judge-to-human kappa.
  - Failure-mode Pareto.
  - Golden-set freshness.

### Use vs build

- **Use:**
  - **AgentCore Evaluations** (GA since 31 Mar 2026, listed in ap-southeast-1) for online sampling of live traces, on-demand CI runs, built-in and custom evaluators, and ground truth (expectedResponse, assertions, expectedTrajectory). Built-in evaluators use global cross-region inference from Singapore, so strict and regulated tenants use custom LLM or Lambda evaluators only. There is no native human-label ingestion: adjudicated labels are passed to custom evaluators as ground truth (verified 22 Nov 2026).
  - CloudWatch GenAI observability.
  - The Guardrails sensitive-information filter for redaction, with the SDK custom recogniser for TH, MS, ID and TL.
  - Prompt Management for version IDs.
- **Build** (small):
  - feedback API on Lambda;
  - sampler on EventBridge and Step Functions, reusing the `hitl` pattern;
  - a `shadcn/ui` + Hexel split-screen HITL review queue (see `docs/ux-spec.md`);
  - the candidates generator and promotion PR flow;
  - a calibration calculator (`cohen_kappa_score`).
- **Optional:** Bedrock human evaluation jobs for batch expert rounds. CreateEvaluationJob is available in ap-southeast-1 and the human (bring-your-own work team) type is documented, but no region list for human jobs was found; preflight checks it in the configured region.
- **Never build:**
  - any automatic path from feedback to prompt or KB changes;
  - training on thumbs, or using thumbs as a reward;
  - stored comments by default for regulated tenants;
  - feedback pooled across tenants.

Still to verify:

- the human evaluation job type in ap-southeast-1 and other configured regions (the API and job type are documented; the human-job region list isn't).

## Where to use the SDK and CLI

The library holds the logic. The CLI is a thin shell over it: each command parses flags, calls one public library function and prints JSON that matches a contract. The CLI, its MCP mode, CI and tests therefore share one code path. Anything enforced only in the CLI can be bypassed by calling the library, so limits such as budgets and region live in the library or in AWS (SCPs, permission boundaries, Budgets actions).

### Which tool for which job

| Situation | Use |
| --- | --- |
| Code running inside the deployed app (Lambda, AgentCore, UI) | Runtime library (`onech.aiapps`, `@onech/aiapps`) |
| Declaring AWS resources | Constructs (`Solution`), decided at synth time from `onech.yaml` |
| Customer + 1CloudHub discovery, policy intake, blocker tracking and sign-off | Shared authoring UI (thin client over `contracts/` and `compose`/`deps` JSON; commits to git) |
| Starting a customer solution | Recipe through `onech aiapps generate` |
| Deal-specific glue | Customer-owned code in the generated repo |
| Classical ML, fine-tuning, or probabilistic forecasting (e.g. Amazon SageMaker training/endpoints, P10/P50/P90, MAPE/MASE/pinball-loss backtesting) | Customer repo with plain AWS CDK (declared under `escape_hatches:` in `onech.yaml`); invoke inference inside `@jobs.step` (`StepEnvelope[T]`). Promote to SDK only after 3+ customer groups |
| Logic needed by 3+ customer groups | Promote from the customer repo into the SDK |
| CI step or anything that must be reproducible | CLI: no TTY, `--json`, exit codes, content hash |
| Coding agent action | CLI in MCP mode, a few workflow verbs (discover, compose, validate, gate, try, compare, doctor), not one tool per function |
| Change board approval | CLI plan or report artefact; the pipeline applies exactly that artefact |
| Prompt or rule change by a business user | Runtime config publish through the UI, with the eval gate |
| Developer prompt or model tuning | `onech aiapps experiment` then `promote` as a PR |
| Upgrades | `onech aiapps upgrade` (versioned migrations shipped in the wheel) plus `copier update`, as a PR |
| Account controls, account vending, one-off console checks | Plain AWS |

### Patterns

1. **Golden path.** `discover → compose → deps → preflight → generate → gate → deploy`. Each command prints the next one. Plain CDK or boto3 beside `Solution` is the escape hatch.
2. **Config in, JSON out.** `onech.yaml` in git is the only source of truth. Every artefact carries the commit SHA and a content hash, and flags may narrow config but never override it.
3. **Escape hatches everywhere.** Every construct exposes its L1/L2 children and accepts overrides, and `cdk synth` output stays readable.
4. **Owned zones.** Managed files carry a header and a hash manifest. Customer code lives in separate modules and extension points, so `copier update` replays the project's diff cleanly: it regenerates from the old and new template and reapplies the diff, needs a valid .copier-answers.yml, and writes inline merge markers by default (verified 22 Nov 2026).
5. **Wrappers must enforce something.** A library function exists only if it adds an invariant (tenancy, KMS, audit, eval hook, retries). Each public function's docstring names it.
6. **Plan, then apply.** Production changes are a saved, hashed changeset that a human approves and the pipeline role applies.

### Anti-patterns, and the guard for each

| Anti-pattern | Guard |
| --- | --- |
| Customer-specific logic added to the SDK behind a flag | SDK PRs need a `customer_groups:` list of 3+; lint fails on customer names in SDK code |
| CLI run at runtime or bundled in a Lambda or container | CLI exits 12 when it detects a Lambda or ECS runtime; bundle lint fails if the CLI package is in an asset |
| Deploys from a laptop | `deploy` needs a CI identity (OIDC or CodeBuild); otherwise exit 12, except in accounts tagged sandbox |
| Interactive prompts in CI or agents | No TTY plus a missing answer exits 64 and names the key; never a silent default |
| Agents scraping CLI text or importing internals to skip gates | Every command has `--json` with a schema; gate modules are private; destructive commands need `--confirm=<stack>` |
| Local CLI state disagreeing with git | Release/CI commands (`deploy`, `promote`, `gate --ci`) read committed `onech.yaml` only and exit 12 on a dirty config tree; local dev commands (`discover`, `compose`, `validate`, `preflight`, `try`) allow uncommitted edits |
| Version skew between CLI, library and constructs | `onech.yaml` pins `sdk_version`; `doctor` and `gate` exit 14 outside the compatibility range |
| An SDK release replacing a stateful resource (changed logical ID) | Logical IDs pinned, `RemovalPolicy.RETAIN`, `cdk refactor`; `gate` exits 15 on a replace or delete of a stateful resource unless `--allow-replace=<id>` cites a ticket |
| Hand-editing generated files, then losing them on update | `gate` flags edited managed files unless they carry an `onech:owned-by-customer` marker, which also takes them out of updates |
| Bypassing customer change control | Environments tagged `change_control: required` need `--change-ref` on `deploy` and `promote`, else exit 13; approver must differ from author |
| Lock-in after handover | Source-available in Phase 1 → public Apache-2.0 after the 3 open-source gates; `onech aiapps eject` (dry run) in the handover checklist; gate fails if any build or runtime step needs a 1CloudHub-only endpoint or CodeArtifact registry |
| A regulated customer that forbids third-party packages | `policy.yaml: third_party_packages: deny` forces vendored mode (hash-pinned bundle with SBOM) or generated code with no runtime `onech.*` dependency; otherwise compose exits 10 |
| Platform built ahead of adoption | The SDK feedback loop reports unused commands and modules; anything unused across 3+ customer groups is deprecated |

Exit codes 12 to 15 cover these guards: 12 refused context (runtime, laptop deploy, dirty config on release commands), 13 approval or change reference missing, 14 version skew, 15 destructive change blocked.

**Eject contract (`onech aiapps eject [--dry-run] [--registry <url>]`):** Proves and executes 100% customer independence with zero 1CloudHub lock-in. Removes `.copier-answers.yml` (detaching upstream template coupling), rewrites any internal package-mirror references to the customer's registry (or public PyPI/npm where policy allows), locks/vendors dependencies, and asserts zero 1CloudHub endpoints, CodeArtifact URLs, or telemetry hooks exist in code, lockfiles, or `cdk.out`. `--dry-run` validates all assertions without modifying files and runs in Phase 1 PR L5 and Nightly L6 (exits `0` clean, `10` if any 1CloudHub endpoint/registry reference remains, `12` on dirty git tree).

### Don't use the SDK or CLI when

- **The workflow is cyclic, unbounded, or has ill-defined requirements (needs a custom agent harness).** `onech-aiapps` supports bounded, acyclic pipelines (`Workflow` DAGs with finite `ExecutionLimits`) and fixed-cap agents only. `compose`, `validate`, and `gate` exit `10` (`ONECH_SCOPE_UNBOUNDED_WORKFLOW` / `ONECH_SCOPE_ILL_DEFINED_REQUIREMENTS`) and explicitly direct the team to build a custom agent harness outside the SDK when:
  - `requirements.yaml` declares `execution_model: open_ended | autonomous_loop | dynamic_plan` or lacks a typed output schema and verifiable evaluation unit;
  - a pipeline `depends_on` graph or synthesized Step Functions ASL contains a cycle (excluding bounded `Retry <= 5`), an unbounded `Map`, or exceeds `max_steps` (ceiling `20`);
  - an `IngestBucket` / `@on_s3_event` target writes to a prefix overlapping its own or an upstream trigger prefix.
- The project has no AI capability or does not run on AWS. Compose exits 10.
- The logic serves one customer group. Keep it in the customer repo.
- It is a throwaway demo of under about two weeks with no path to production. Build it at the POC tier (one recipe, no ControlPlane, evals reported only) or with plain boto3. Compose refuses the POC tier for a prod environment.
- The customer cannot rebuild, operate or eject without 1CloudHub after handover.
- The change would skip the customer's change control.

### Shared authoring UI (customer and 1CloudHub)

Stages 0 and 1 (Discover and Compose) involve customer stakeholders — infosec, cloud ops and business sponsors — who should not have to edit raw YAML or track blockers over email and spreadsheets. A shared authoring UI provides common ground between the customer and 1CloudHub while keeping the CLI, library and git as the single engine and source of truth.

| Surface | Customer action | 1CloudHub action | Underlying artefact |
| --- | --- | --- | --- |
| Requirements and policy intake | Select use cases, languages, volumes, residency rules, IdP and model opt-ins | Co-author live in discovery sessions; surface policy conflicts immediately (exit 10) | `requirements.yaml`, `policy.yaml`, `customer.json` |
| Account discovery and fallback | Download the read-only CloudShell script and upload `environment.yaml` / `preflight.json`, or fill the fallback questionnaire (VPC, subnets, egress) | Inspect `_source` provenance on every field (`scan`, `customer_run_scan`, `questionnaire`, `assumed_strict`) | `environment.yaml`, `preflight.json` |
| Readiness and blocker board | Resolve `owner: customer` leaves (supply KMS/secret ARNs, approve waivers where allowed) | Track deal readiness % and resolve `owner: 1cloudhub` leaves | `deps.json`, `gaps.yaml` |
| Composition, BOM and sign-off | Review resolved stack, residency exceptions and monthly cost range, then sign off | Export signed bundle or open PR into the customer repo to trigger `generate` | `onech.yaml`, `composition.md`, `bom.json` |

**Rules**

- **Thin UI, zero duplicated logic:** Phase 1 static mode (`UI-S1-STATIC`) validates forms directly against `contracts/*.schema.json` (via `ajv`/`zod`), renders CLI-generated `deps.json`/`bom.json`/`state.json` artefacts read-only, and exports YAML/PR packs without duplicating Python `compose` logic in TypeScript. An optional local CLI bridge (`onech aiapps ui`) invokes Python `compose`, `deps` and `validate` directly on an SA's laptop; Phase 2 hosted mode invokes them server-side.
- **Git stays the only source of truth:** Saving or signing off exports a hashed bundle or opens a PR to the customer repo. The authoring UI never runs `deploy`, never writes directly to a protected branch and never bypasses `onech aiapps gate`.
- **No secret values:** Accepts resource ARNs and IDs only (KMS, Secrets Manager, VPC, subnets, IdP issuer), enforcing the same secret-handling boundary as the CLI.
- **Zero-TPRM mode for BFSI and AWS co-sell output:** Phase 1 ships `UI-S1-STATIC` as a pure offline, zero-backend static web form and readiness viewer (zero Bedrock, zero Jev, zero email/backend; runs locally in browser or inside the customer's own AWS account/Git repo via PRs) — this remains the permanent mode for BFSI and regulated buyers so discovery never triggers an 8–16 week SaaS TPRM review. Phase 2 adds an optional hosted multi-user workspace (`UI-S1-P2`, with Share/SES notifications and Bedrock/in-account Strands-Decider System-1) for non-regulated customers once validated across 3 customer groups. Stage 1 can also emit an **AWS Co-Sell & Funding Pack** (projected 12-month Bedrock/AgentCore/Aurora ARR from `bom.json` for ACE/MAP/GenAI funding).


## Agentic development

The SDK is built so that coding agents can deliver a customer solution with two mandatory pipeline checkpoints (the spec and the production deploy) plus the change approvals below.

**SDK for agents**

- Version-matched docs ship inside the wheel (`onech/aiapps/_docs/`). Copier writes a short managed block in `AGENTS.md` that indexes them and lists only the onech-specific rules. `CLAUDE.md` imports `AGENTS.md`. Agent context budget: AGENTS.md ≤ 8 KB and each decision record within its size budget; the gate checks both.
- Agents run `onech aiapps validate` after every edit. It checks the strict pydantic schemas (`extra="forbid"`) and the exported JSON Schema. The SDK ships `py.typed`, explicit `__all__` exports, and `_internal` private modules.
- Every `OnechError` carries `code`, `cause`, `valid_values`, `fix`, `doc_path` (verified by L1 tests to resolve in `_docs/`), `retryable: bool`, and `http_status: int | None` (auto-mapped to RFC 7807 in `onech.aiapps.api`). Core subclasses: `ConfigError`, `PolicyViolationError`, `ResidencyError`, `QuotaExceededError`, `AuthError`, `ExternalServiceError`, `LoopDetectedError`, `MaxHopsExceededError`, `DeadlineExceededError`.
- Skills are only for multi-step jobs: add a review step, add a source, upgrade 1.x to 2.x. A docs MCP server is supplementary.
- An agent eval harness of 20–50 customer-style tasks runs in CI across Claude Code, Codex, Kiro and Q Developer.

**CLI for agents**

- **Canonical global flags:** `--output human|json` (with `--json` alias; `--format` reserved for domain renderers like `deps graph --format mermaid|json`), `--env <name>`, `--config <path>`, `--non-interactive` (also honored via `CI=true`, avoiding PTY hangs), `--no-color` (and `NO_COLOR`), `-q/--quiet`, `-v/--verbose`, `--version`, `-h/--help`.
- **Operational config precedence:** CLI flags > `ONECH_*` env vars > `environments:` overlay > `onech.yaml` > profile defaults. Every AWS-touching command asserts the active STS `account_id` and `region` against `onech.yaml`.
- JSON goes to stdout whenever stdout is not a TTY (or `--output json` is passed), with `schema_version` on every payload and zero Rich/warning leakage. Logs and next-step hints go to stderr when outputting JSON.
- The CLI never prompts without a TTY or under `--non-interactive`. It offers `--dry-run` and plan/apply.
- Outputs are deterministic, with a content hash.
- `describe` and `schema` commands are generated from the contracts (JSON Schema), and `onech aiapps mcp` exposes the same commands as tools.
- Exit codes (Typer/Click usage exit `2` is remapped to `64`):

| Code | Meaning |
| --- | --- |
| 0 | OK |
| 1 | Unhandled internal error |
| 64 | Usage error (missing flag/key, invalid CLI args) |
| 10 | Policy conflict or out-of-scope workflow (incl. unbounded/cyclic/ill-defined → custom agent harness) |
| 11 | Gaps found (unresolved blocking leaves) |
| 3 | Not found |
| 4 | Auth |
| 5 | Retryable |
| 6 | Doctor or preflight unhealthy |
| 7 | Quality gate failed (`onech aiapps gate`: lint, tests, evals, secrets, licence, cdk-nag, orphan check) |
| 12 | Refused context (runtime, laptop deploy, dirty config on release commands) |
| 13 | Approval or change reference missing |
| 14 | Version skew (CLI, library, constructs) |
| 15 | Destructive change blocked |
| 130 / 143 | Interrupted (`SIGINT` / `SIGTERM`, after teardown of any temporary probe resources) |

Errors carry a `remediation` with the exact command or edit.

The CLI stays Python, but its output is language-neutral: JSON validated against `contracts/`, the same for TypeScript and Python projects. `onech aiapps gate` runs every quality gate in one command, so any CI (GitHub Actions or CodePipeline/CodeBuild) runs the same checks.

**Pipeline**

1. A human approves the spec.
2. The agent builds in a loop, with turn and token caps.
3. Machine gates through onech aiapps gate: preflight, dependency tree, tests, cdk-nag, cfn-guard, secrets scan, region check, agent authority.
4. Deploy to a leased sandbox account with SCPs, a budget action and a TTL, then run the evals on non-customer golden sets.
5. A second, read-only agent reviews the PR.
6. Staging in the customer account, under a diff policy: no IAM, network or data-store deletions.
7. A human approves the production changeset.

Every new recipe starts with a human reviewing each PR. Autonomy widens after a rolling clean record.

**Guardrails the agent cannot change**

- Tests, golden sets, gate thresholds, cdk-nag suppressions and CI files sit in protected paths (CODEOWNERS plus deny rules). Golden-query eval cases and copier update changes to these paths open a PR that needs CODEOWNERS approval, never a direct write.
- No standing credentials. The agent commits; the pipeline role deploys. A permission boundary denies `iam:*` writes and KMS deletion. SCPs deny deletes on data stores and any region other than the solution's configured region (default ap-southeast-1).
- Customer documents, websites and issues are data, never instructions. The agent that reads them holds no tools that act.
- Packages come only from a pinned package mirror (1CloudHub internal mirror during pre-handover delivery; customer-owned mirror or public PyPI after handover). Install scripts are disabled, and any new dependency needs approval.
- Each run has a cost ceiling: max turns, a timeout, and a budget action per sandbox account.
- Every run's transcript, cost and diff is kept as audit evidence.

**Decisions and claims.** `decisions/` holds one record per decision, moving proposed → taken → applied → superseded; the gate flags any decision taken but not applied. Customer-facing outputs pass a `claims.yaml` gate: no benchmark or performance claim without a verified entry.

**Humans approve:**

- the spec;
- production deploys, and any IAM, network or data-store change;
- residency and model-routing changes;
- any change to tests, gates or `policy.yaml`;
- go-live for regulated customers, signed by a named person.

## Monorepo, tooling and release

One repo, `onech-aiapps`, publishes every package from a single lockstep version; customer projects are generated from Copier recipes and pulled forward with `copier update`.

```
onech-aiapps/
├─ AGENTS.md               # compact SDK index for coding agents (≤ 8 KB, checked by the gate)
├─ contracts/              # JSON Schema + OpenAPI: the source of truth for both runtimes
├─ packages/
│  ├─ aiapps/              # onech-aiapps: thin Python runtime (import onech.aiapps)
│  ├─ aiapps-cli/          # onech-aiapps-cli: CLI + Copier/preflight/gate tooling (never bundled in Lambda assets)
│  ├─ aiapps-ts/           # @onech/aiapps: thin TypeScript runtime
│  ├─ aiapps-cdk/          # Phase 1 Python (jsii-safe) -> Phase 3 TypeScript + jsii: @onech/aiapps-cdk, onech-aiapps-cdk
│  ├─ aiapps-ui/           # @onech/aiapps-ui (shadcn/ui + Radix + Hexel composites)
│  └─ aiapps-chat-widget/  # @onech/aiapps-chat-widget (Vercel AI SDK / AI Elements widget)
├─ recipes/
│  ├─ doc-ai-erp/          # Copier template
│  ├─ website-chatbot/
│  └─ data-chat/
├─ regions/<region>.json   # one service + model availability snapshot per region
├─ pricing/<region>.json   # offline AWS Price List fallback snapshot per region (live fetch at run start)
├─ priors.yaml             # public Bedrock cost-accuracy Pareto baseline (overridable by 1CloudHub commercial priors)
├─ decisions/              # decision register: proposed → taken → applied → superseded
├─ evals/golden/           # shared golden sets per offer and language (no customer data)
└─ sandbox/                # nightly deploys of the standard, budget, strict and hardened stacks, per tenancy mode
```

| Need | Tool |
| --- | --- |
| Python packages | uv workspace |
| JS packages | pnpm workspace; jsii builds the CDK package for npm and PyPI |
| Registry | Internal CodeArtifact mirror during Phase 1 source-available dev; public PyPI + npm (Apache-2.0) after the 3 open-source gates. Customers mirror into their own registry with zero post-handover 1CloudHub CodeArtifact dependency |
| Versioning | release-please, one version for all packages; semver with a 2-release deprecation window |
| Customer projects | Copier templates; Renovate bumps SDK versions in each customer repo |
| CI | `onech aiapps gate --mode pr` (strictly offline, zero AWS credentials, parallel L0–L3 + L5a/L5b + static Blueprint TS/axe-core, `< 12 min` wall-clock) on pull requests; `onech aiapps gate --mode deploy` (live `preflight`, `evals`, and L6 deploy checks) in target AWS account pipelines. The frontend is built in CI and deployed to S3 behind CloudFront OAC |
| Coding agents | AGENTS.md index (≤ 8 KB, checked by the gate), llms.txt, a Claude Code plugin with upgrade and new-recipe skills |

Pinned upstreams, bumped quarterly with contract tests: strands-agents, aws-cdk-lib, jsii, Vercel AI SDK (`ai`, `@ai-sdk/react`), `radix-ui` / `shadcn/ui`.

Operations: per-environment differences live in `environments:` overlays in onech.yaml. Schema changes ship as numbered migrations plus a seed format, each with a rollback. Resource names are deterministic, and data stores never get random names.

## Quality gates

A release ships only when every applicable gate below passes in CI (`onech aiapps gate --mode pr` offline on PRs with zero AWS credentials; `onech aiapps gate --mode deploy` in the target account before deploy); each gate blocks the merge or deploy, not just warns. Evals on customer data run in the customer account's pipeline, never in 1CloudHub's sandbox.

| Gate | What it checks | Fails when |
| --- | --- | --- |
| Region and residency | `aiapps.region`, and every service, model ID and endpoint in onech.yaml, against `regions/<region>.json` (one snapshot per region, refreshed weekly) | A model or service isn't callable in the configured region; strict uses a non-in-region model; geo inference runs outside what `data_residency` allows; a finance or PII profile leaves the region without a policy allowance; or the standard profile's global inference exception isn't recorded in composition.md |
| Model lifecycle | End-of-life dates in the model registry | A configured model reaches EOL within 60 days |
| Eval | Per-deal gates at or above the SDK floor, with optional dated milestones (for example 70% → 90% → target) and an `owner` for prompt accuracy; each declares its unit (field, line, document or set). Set sizes are tiered (see Output quality): POC/pilot sets report only; production sets need 100 items per language for chat, 100 labelled documents or lines for doc AI, or 50 sets for reconcile, each run K ≥ 3 times. Classification: macro-F1 and per-class recall. Reconciliation: golden sets of document groups; false matches, exception accuracy and SOP clause accuracy. Voice: WER. Plus valid JSON, cost per unit and p95 latency | Any metric's 95% CI lower bound (Wilson for pass rates) is below its current milestone or deal gate (defaults: chat pass rate 90%; doc-AI field accuracy 95%); any false match in reconciliation; or cost above the task or tenant budget |
| Contract tests | `Db` suite on Postgres (testcontainers), `Principal` suite with Cognito and Entra token fixtures, `ModelClient` suite (tools, JSON, images, guardrail blocks), `sap` suite on a mock OData service with idempotency on `document_id`, `hitl` task-token suite, `storage` KMS suite | Any adapter breaks its interface |
| cdk-nag and cfn-guard | `cdk synth` snapshot, cdk-nag and cfn-guard rules for each supported stack | A new finding without a documented suppression |
| Licence | Dependency scan of Python and npm trees, plus an SBOM and Trivy/OSV binary scan of every vendored layer and asset zip (licence metadata may be stripped), against `licences.csv` | Anything outside MIT, Apache-2.0, BSD, ISC or MIT-0, other than a listed LGPL exception (unmodified `psycopg 3` dynamically linked against an OS/Lambda-layer `libpq`, or Legal-approved `psycopg[binary]` entry in `licences.csv` with Trivy binary scanning of built Lambda zips), MPL-2.0 for unmodified files, or HPND; or a known trap (PyMuPDF, replaced by pypdfium2; Marker weights, MinerU, Open WebUI, Dify) |
| Secrets scan | Every file in the repo and in build output | A secret value appears in any file |
| Dependency tree complete | `deps.json` from compose; `gaps.yaml` is its view of unresolved blocking leaves | A blocking leaf is neither verified nor waived at generate or deploy, or a requirement change re-opened a subtree (linked to the preflight gate) |
| Judge calibration | `judge_calibration.json` for every judge the eval gate uses | A judge is below TPR 0.85, TNR 0.85 or kappa 0.6, or was not re-validated after a model or prompt change |
| Ontology drift and accuracy | Ontology mappings against `information_schema` and source schema versions; golden-query evals | A mapping mismatch, or golden-query accuracy regresses |
| `delete_subject` (nightly) | End-to-end erasure of a test subject across S3, vectors, Postgres and crypto-shredded locked logs | Any store still returns the subject after the stated SLA |
| Agent eval harness | 20–50 customer-style tasks across Claude Code, Codex, Kiro and Q Developer | The task pass rate falls below its threshold |
| Tenant isolation (multi\_company, pooled) | tenant\_id and FORCE RLS on every SDK table; app role owns nothing; deny on NULL tenant; S3 prefix and KMS encryption context per tenant; KB ACL tenant filter; cross-tenant probe suite | Any table lacks tenant\_id or FORCE RLS, the app role owns a table, or any probe returns another tenant's data |
| Agent authority | Tool-effect declarations (read, write, outbound) and the agent graph in cdk synth | An undeclared effect, a tool on the agent that admits untrusted content, an untrusted-to-outbound path without a human evidence step, or a role granted to an agent |
| Runtime config publish | evals.run\_eval on the tenant's sample set at each publish | The tenant's gate is not met: publish is blocked and the attempt audited |
| Decisions register | decisions/ records and their status | A decision is marked taken but not applied |
| Claims | claims.yaml against customer-facing outputs | A benchmark or performance claim has no verified entry |
| Agent context budget | AGENTS.md size and decision-record sizes | AGENTS.md exceeds 8 KB, or a decision record exceeds its size budget |
| Experiment hygiene | Declared variants, CI reported, holdout untouched: variants.yaml and experiment.json behind every promoted variant, and the held-out set's access log | A variant or primary metric was not declared before the run, a difference has no CI, or an experiment or optimiser read the holdout |
| Preflight | onech aiapps preflight in the target account: identity, region and model access, quotas, account guardrails, keys, IdP, VPC network, repo, data sources, cost | Any check is not ok in the target account before deploy (warnings block only with --strict, always on hardened) |

Security defaults are built in rather than tested afterwards: missing role claim = deny, MFA required in `strict`, prompt content capture off in traces, PII scrubbing in logs, customer-managed KMS keys on log groups.

## SDK feedback loop

Every implementation should make the SDK better. Each customer build produces a structured report covering four things:

- how the SDK was used;
- how much of the build used it;
- what had to be hand-built;
- what broke on upgrade.

The report never carries customer-sensitive information. A green team and a red team reviewed the design against prior art: Go telemetry (local by default, opt-in), AWS CDK construct metadata, Homebrew and VS Code telemetry levels, Mozilla's data review, and Rust's Crater runs.

**Rules**

1. **No automatic telemetry.** The runtime, constructs and CLI never open a connection to 1CloudHub.
2. **Opt-in per customer.** Lives in a separate opt-in addendum (off by default, so infosec review never blocks SOW signature). Regulated banks (MAS, BNM, BSP, OJK) need written sign-off from their infosec team.
3. **Local first.** The report is written into the customer's repo under `.onech/feedback/` (gitignored until approved). A named customer approver reviews exactly the bytes that will leave, then a person sends it.
4. **Facts come from tools, not the agent.** The report is built deterministically from:
   - static analysis of imports;
   - the `cdk.out` construct tree;
   - Copier template drift, from re-rendering the template at the recorded commit and diffing it with the repo.

   The agent may only pick enum categories and SDK symbol names. No prose written by the LLM is sent.
5. **Allow-list schema.** `onech.feedback/1.x` is a JSON Schema with `additionalProperties: false`. Values are enums, SDK names, versions, booleans and buckets. The schema is published and every field has a sensitivity rating. Anything that doesn't match blocks export.
6. **Never collected:**
   - code, snippets or diffs;
   - identifiers: table or entity names, ontology terms, URLs, ARNs, account IDs, bucket names, SAP codes;
   - config values, error text, logs and stack traces;
   - git metadata;
   - prompts or agent context;
   - customer, country or industry tags.

### What the report contains

```json
{
  "schema": "onech.feedback/1.0",
  "sdk_version": "1.8.2",
  "install_id": "h:9f3c…",
  "phase": "go_live",
  "usage": {
    "modules": {"llm": "used", "hitl": "used", "auth": "replaced", "ontology": "absent"},
    "constructs": {"Solution": 1, "Workflow": 2, "Knowledge": 1},
    "recipes": ["doc-ai-erp@1.8.2"], "ui": "byo",
    "config_keys_set": ["llm.models.judge", "auth.mode"]
  },
  "coverage": {
    "construct_share": "50-75",
    "import_share": ">75",
    "template_drift_files": "10-20",
    "unmanaged_code": "25-50"
  },
  "hand_built": [
    {"category": "llm.preprocess", "fingerprint": "hmac:5b1e…", "size": "100-300", "aws_services": ["comprehend"], "gap_note_id": "g1"}
  ],
  "friction": [
    {"kind": "break", "from": "1.7.0", "to": "1.8.2", "symbol": "JobQueue.retry_policy", "resolution": "manual_edit", "time": "30-60m", "repro": true},
    {"kind": "doc_gap", "symbol": "auth.mode"}
  ],
  "gap_notes": [{"id": "g1", "text": "Need PII redaction before LLM calls", "written_by": "human"}],
  "agent": {"harness": "claude-code", "human_interventions": "1-5"},
  "approval": {"role": "customer_tech_lead", "sha256": "…", "date": "2026-11-22"}
}
```

**Coverage** is reported in buckets (`<25`, `25-50`, `50-75`, `>75`) and is diagnostic only. It is never a KPI or a target for agents, because a target would push agents to force SDK use where hand-building is better.

| Measure | How it is computed |
| --- | --- |
| Module status | For each module: `used`, `replaced` (the same AWS service called directly) or `absent` |
| `construct_share` | L1 resources in `cdk.out/tree.json` whose nearest construct comes from `onech_aiapps`, divided by all L1 resources |
| `import_share` | `onech.aiapps` imports divided by all AWS and infrastructure library imports in first-party code |
| `template_drift_files` | Files that differ from the re-rendered template |
| `unmanaged_code` | Lines outside template output and `# onech:managed` blocks, divided by all first-party lines |

**Hand-built features** are sent as a category, a size bucket, AWS service names and a fingerprint: a keyed hash (HMAC) of the normalised AST shape, never an unsalted one, so nobody can confirm a guess by hashing known code. The usage block records the UI as `shadcn` or `byo` (bring your own UI). The fingerprint lets the same feature be matched across customers without sending code. Only a person writes the optional `gap_notes` text, and it must be safe to make public.

**Breaking changes** must include a minimal repro written against the public SDK only. Without one they are recorded as `repro: false` and carry less weight.

### Commands and checkpoints

- `onech aiapps report note --kind bug|doc_gap|break|workaround --symbol <sdk symbol>`: the `onech-feedback` skill tells the agent to log friction as it happens.
- `onech aiapps report collect | redact | review | approve | export --to pr|s3|file`:
  - **collect** writes the raw facts.
  - **redact** applies the allow-list and runs gitleaks, Presidio and a deny-list of the customer's own identifiers taken from `.copier-answers.yml`. Any hit blocks export.
  - **review** shows the exact outgoing bytes.
  - **approve** records the approver's role and a hash.
- Checkpoints:
  - at the end of the build, after `validate` and `cdk synth`;
  - after every `copier update`;
  - at go-live, the report that needs approval;
  - optionally, during just-in-time support sessions.
- Transport:
  - **Default:** the approved report is committed in the customer repo, and a 1CloudHub engineer opens a PR on the private `onech-aiapps-feedback` repo.
  - **Fallbacks:** a presigned write-only S3 drop in ap-southeast-1, or a file handed over at a support session. Customers that allow no egress use the file.

### Triage at 1CloudHub

- Reports are untrusted data. They are validated against the schema on arrival and loaded into a DuckDB or Athena table. SDK-team agents see only aggregates, never raw reports, and every SDK change is written by a person.
- Hand-built clusters, matched by fingerprint and category:
  - **3 or more** distinct customer groups (not deals): an upstream candidate, which matches the lean rule. The feature is rebuilt clean-room unless the customer has granted a contribution licence.
  - **2 customer** groups, or repeats within one group: the watchlist. The current lists are in Stress test findings (Nov 2026).
- Each break becomes three things:
  - a release-note entry;
  - a codemod in `onech aiapps migrate` (LibCST);
  - a regression task in the agent eval harness that replays the upgrade.
- Each doc gap becomes a fix to the bundled docs or `AGENTS.md`, plus a skill eval case.
- **Compatibility corpus, Crater-style:** before each release, the new SDK version is run against synthetic repos generated from every recipe and option combination. This catches breaks before customers do.
- Aggregates shared beyond the SDK team need at least 3 customers in every cell. A summary per release goes back to participating customers.
- One named owner reviews reports monthly. If nobody acts on them for two quarters, the loop is paused.

### IP ownership, open-source boundary and commercial model

Of 83 SOW documents reviewed (as of 20 Nov 2026), 3 have a real IP clause and they conflict; about 40 have none; and none explicitly allows shipping 1CloudHub packages as dependencies. Before Deal 1, every SOW must attach a standard 1-page **3-bucket IP schedule**:

| Bucket | What it covers | Owner & licence |
| --- | --- | --- |
| 1 Customer foreground IP | Customer repo, `onech.yaml`, prompts, golden sets, ontology, business rules, fine-tuned/calibrated artefacts and deployed AWS stack | **100% customer-owned** on payment |
| 2 Customer build graph (SDK, CDK, CLI & UI) | `onech-aiapps`, `@onech/aiapps`, `onech-aiapps-cdk`, `contracts/`, CLI, recipes, **and `@onech/aiapps-ui` + `@onech/aiapps-chat-widget`** (or Copier-scaffolded source) | **100% ejectable, Apache-2.0** (source-available to customers until Phase 1 review passes). Backed by a commercial SOW warranty, IP indemnity and 72-hour critical CVE SLA (remediation or documented mitigating control such as WAF/config toggle when an upstream patch is unavailable) during support (never hiding behind Apache-2.0 "AS IS"). Zero build or runtime dependency on 1CloudHub's CodeArtifact after handover |
| 3 1CloudHub proprietary commercial IP | Regulated compliance evidence packs (MAS AI RM, BNM RMiT Appendix 10, BSP 1137, MY TIA), maintained vertical/regional domain packs & golden eval suites, hosted Phase 2 Authoring/Compliance Workspace, `priors.yaml` benchmark registry, and Phase 3 `pooled` ControlPlane | **100% 1CloudHub-owned**; never embedded in a single-tenant customer's runtime or required to rebuild, operate or eject the deployed app |

**Rules for open-sourcing and commercial packaging**

- **Open source, not open contribution:** Public Apache-2.0 exists for enterprise trust, infosec auditability and clean `onech aiapps eject` — not to solicit external feature PRs. `CONTRIBUTING.md` states this explicitly.
- **When to open-source:** Start source-available to customers during Phase 1; publish publicly under Apache-2.0 only after (1) Legal deploys the 3-bucket SOW schedule, (2) 3–5 real deals stabilize `onech.yaml` and `contracts/` v1, and (3) `onech aiapps eject` passes end-to-end with zero 1CloudHub registry or API dependencies.
- **Tight SOW boundaries:** "Generic enhancements" and "residual knowledge" explicitly exclude customer business rules, prompts, domain ontologies, eval datasets and security/architecture metadata. Upstreaming telemetry (`onech.feedback/1.0`) stays strictly opt-in in a separate addendum so infosec review never blocks deal signature.
- **Commercial packaging:** Capture SDK efficiency via **fixed-price outcome packages** (AWS Marketplace Professional Services for EDP retirement), not T&M day rates. Package `priors.yaml` + quarterly shadow replay + AWS Cost Explorer EDP reconciliation as a **recurring Managed AI FinOps & Optimization subscription** (Phase 2/3 AWS Marketplace SaaS SKU).
- **Support boundary on forks:** SLA/upgrade coverage applies only to unmodified managed zones (verified by hash manifest); `onech:owned-by-customer` forks and ejected repos move to T&M/best-effort support.

### Inputs and outputs

- **In:** the source tree, `cdk.out/tree.json`, `.copier-answers.yml`, the template at the recorded commit, the agent's friction notes, lockfiles, and human gap notes.
- **Out, customer side:**
  - `.onech/feedback/<ts>.report.json`;
  - the review page;
  - the approval record;
  - the export artefact.
- **Out, 1CloudHub side:**
  - backlog items and upstream candidates;
  - release notes;
  - codemods;
  - eval harness tasks;
  - compatibility corpus results;
  - the per-release summary.

Still to verify:

- the `tree.json` construct-path structure (not confirmed in the docs) against a real `cdk.out`;
- Presidio and LibCST behaviour against their current docs;
- the signed SOW legal pages behind the IP-clause review.

## Stress test findings (Nov 2026)

Four stress tests against real 1CloudHub builds put SDK coverage at 30–75% per deal. None meets the build plan's ≤ 20% hand-written target (a one-off port acceptance measure, not a coverage KPI), so the spec changed in the places listed below.

| Build | Scope | Language |
| --- | --- | --- |
| RGE invoice AI (deal B02, repo RGE-OCR-PROD) | Invoices into SAP ECC via BTP, writing to Z tables | 71% TypeScript |
| Panasonic A04 VoC, A02 PMMA, F08 SmartScan, A01 PAPAMY | Voice (Taglish); GL tax classification from Excel; a multi-company platform; Pre-GR | 92–99% TypeScript |
| Reconcile | 1CloudHub's multi-tenant SaaS product | All TypeScript |
| ReconcileAI-CDK | 1CloudHub's CDK deployment | Python |

On RGE, the SAP work was 62% of hours (224 of \~362 WBS hours), and the SDK saves none of it. ERP-side work is now stated as outside SDK savings.

What held: Strands on AgentCore; the global-inference exception; confidence-based routing; the audit table; xlsx written only from approved records; the secrets, licence and IaC gates, which would have caught committed passwords in two repos and PyMuPDF in RGE's layers; and the 3-customer-group rule.

| Change | What changed | Where |
| --- | --- | --- |
| Language | CDK in TypeScript with jsii (npm and PyPI); language-neutral contracts as the source of truth; thin TypeScript runtime `@onech/aiapps`; Python keeps agents, docai, data and ontology | [Packages and modules](#packages-and-modules), [Monorepo](#monorepo-tooling-and-release), [Testing](#testing) |
| Tenancy | `single` (default), `multi_company`, `pooled` | [Configuration](#configuration), [Quality gates](#quality-gates) |
| Runtime config | Versioned tenant config in the DB, draft → test → publish, eval-gated and audited | [Configuration](#configuration) |
| Gates per contract | Per-deal gates above an SDK floor, dated milestones, an owner; classification, reconciliation and WER metrics; a declared evaluation unit | [Quality gates](#quality-gates), [Output quality](#output-quality), [Inputs and outputs](#inputs-and-outputs) |
| SAP | `sap.kind`, `write_mode`, `read_po()` and lookups; SAP-confirmed corrections as Tier 2 labels; ABAP and BTP in the SOW | [Data and ontology](#data-and-ontology), [Human feedback](#human-feedback) |
| docai | Engines with quotas, preprocessing, page selection, document sets, runtime document types, tabular input, `[voice]`, template Excel, language sets | [Packages and modules](#packages-and-modules), [Stage 4](#stage-4-run-module-contracts) |
| Reconcile recipe | MatchResult, exact and semantic comparators, N-way consolidation, Fargate or Batch for long runs | [Stage 4](#stage-4-run-module-contracts) |
| Regions and inference | `regions/<region>.json` per region, `inference: geo`, in-region for finance and PII, runtime resolver | [Configuration](#configuration), [Quality gates](#quality-gates) |
| Cost | Per-task and per-tenant budgets, server-side quota, cost dashboard and audit viewer | [Configuration](#configuration), [Packages and modules](#packages-and-modules) |
| Upstream rule | Distinct customer groups, not deals | [Purpose and principles](#purpose-and-principles), [SDK feedback loop](#sdk-feedback-loop) |
| Agent authority | Tool effects, no tools on the untrusted-content agent, no untrusted-to-outbound path, quorum and segregation, minor-unit money, ontology classification and taxonomies | [Stage 4](#stage-4-run-module-contracts), [Ontology](#ontology) |
| Operations | Deterministic names, `environments:`, migrations, SBOM on layers, licence decisions, CI frontend, BYO UI, one gate command, `decisions/`, `claims.yaml`, keyed fingerprint, context budget | [Monorepo](#monorepo-tooling-and-release), [Agentic development](#agentic-development), [Quality gates](#quality-gates), [SDK feedback loop](#sdk-feedback-loop) |
| Auth | Entra direct as a first-class mode; group claims beside app roles | [Configuration](#configuration) |
| Build plan | jsii, TypeScript runtime and tenancy work; re-baseline; app-layer scope | [Build plan](#build-plan) |

Upstream candidates: runtime document-type schema config, token usage tracking with a cost UI, the audit viewer, and template Excel export. Watchlist: a deterministic matching engine, reconciliation rule config, cross-document consolidation, AgentCore CDK deploy, and OTel agent tracing.

## Testing

This section covers how the SDK, CLI, recipes and generated solutions are tested. Four research agents (functional, performance and quality, UX and DX, security) set it out in Nov 2026. It turns the quality gates above into concrete layers, tools, schedules and pass criteria.

The principle is that pull requests run fast and deterministic, with no AWS credentials and no Bedrock calls. Real AWS, real models and real users are tested nightly, at release and at go-live.

### Test layers

| Layer | What and how | Runs | Budget |
| --- | --- | --- | --- |
| L0 Static | ruff, pyright, eslint, tsc, cfn-lint, cdk-nag | Pre-commit, PR | < 1 min |
| L1 Unit and contract | pytest for Python, vitest or node:test for TypeScript; one contract suite from contracts/ run against both runtimes; pydantic and JSON Schema tests; Hypothesis on compose rules (incl. DAG diamond pruning, cycles, overlay policy invariants); botocore Stubber; moto for S3, Cognito, SFN, DynamoDB; recorded Converse fixtures for Bedrock | PR | About 70% of tests, < 3 min |
| L2 CDK | Python `aws_cdk.assertions` in Phase 1 (`Template.fromStack` in TypeScript/vitest + jsii smoke test in Phase 3); `Annotations` fails on any cdk-nag error; stateful logical-ID stability diff (enforcing exit `15`); cfn-guard on `cdk.out` | PR | < 3 min |
| L3 CLI | Golden JSON files; full exit-code matrix (`0, 1, 3, 4, 5, 6, 7, 10, 11, 12, 13, 14, 15, 64, 130`); every `--output json` validated against its schema with zero stdout log leakage; `< 100 ms` `--help` startup; run twice, byte-identical | PR | < 2 min |
| L4 Workflow and agent | Step Functions TestState API with mocked integrations (bounded `Workflow` DAG, ASL cycle check, `StepEnvelope` circuit breakers); Strands with a stub model plus ToolSimulator; `agentcore dev` smoke test | PR mocked, nightly on real Bedrock | < 5 min on PR |
| L5a Integration and API | `testcontainers` Postgres (Alembic `upgrade -> downgrade -> upgrade`), `schemathesis` against OpenAPI contracts, mock SAP OData fault injection | PR (containers), nightly | < 8 min on PR |
| L5b Recipes | `pytest-copie` generates the repo, then `uv sync`, `cdk synth` and the generated tests; `copier update` from the last two tags with no conflict markers (incl. `onech:owned-by-customer` conflict test) and `onech aiapps eject --dry-run` | PR (one answer set), nightly (full matrix, each tenancy mode) | < 8 min on PR |
| L6 End to end | Ephemeral sandbox accounts in ap-southeast-1: deploy, Playwright on the widget, `shadcn/ui` screens and AG-UI event sequence, `eject` dry-run, then teardown that always runs | Nightly, release | < 30 min deploy (≤ 45 min total) |
| L7 Evals | Golden sets, trajectory evaluators, judge calibration, agent eval harness | Nightly, release gate | Budgeted per run |
| Mutation | mutmut on `config`, compose, `auth` and `ontology` compile | Weekly | Mutation score reported |
| Preflight negative | Seeded faults in a sandbox account (missing model access, blocked egress, a misconfigured private repo); each must be detected as fail | Nightly, on preflight changes | Budgeted per run |
| Dependency tree | Changing a requirement re-opens its subtree in deps.json and blocks deploy until it is complete again | PR | Part of L1 |

The PR pipeline must finish in under 15 minutes.

### Rules

- **Mock Bedrock at our own seam.** moto does not implement Converse, ConverseStream or ApplyGuardrail. `llm` exposes a client protocol, and tests replay recorded Converse JSON. Don't rely on temperature 0: newer Claude models may reject non-default sampling parameters (unverified), and outputs are not deterministic anyway.
- **Assert with tolerance on LLM output.** Check the schema, which tools were called, whether citations are present, and scores against thresholds. Never compare exact strings. Run each golden case K ≥ 3 times and gate on the 95% CI lower bound of its pass rate, not the point estimate.
- **Schemas are contracts.** The JSON Schema and OpenAPI files in `contracts/` are the source of truth; the pydantic models and TypeScript types are generated from them and committed. CI fails if a contract changes without a version bump.
- **Properties for compose.** A valid input always gives a valid `onech.yaml`. Compose is idempotent and order-independent. An invalid input exits 64 or 10 and never crashes.
- **Remove sources of non-determinism.** Inject the clock, sort keys, and normalise paths and asset hashes in CLI output.
- **No emulator as the e2e base.** LocalStack Community ended in March 2026 and commercial use now needs a paid tier. The AWS Emulator (Nov 2026) does not evaluate IAM and its service fidelity varies. Both may be used for local developer loops only. End-to-end tests run in leased sandbox accounts, tagged by run ID, with a budget alarm.
- **Test the things that local tools can't.** AgentCore Memory and Gateway have no local equivalent, so they are tested in the sandbox account.
- **Tests are protected from agents.** `tests/`, golden files, schemas, snapshots and CI config are covered by CODEOWNERS and a PreToolUse hook that blocks edits. A PR fails if executed test-case count or line/branch coverage drops (allowing clean `@pytest.mark.parametrize` refactors without false positives). Golden files change only through `--update-golden` plus human approval. Mutation testing checks that agent-written mocks actually test something: one study found they matched intended behaviour only 45–50% of the time.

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

**Cost-accuracy priors and Pareto shortlisting (AWS Bedrock models only)**

To avoid running hundreds of brute-force grid experiments on every deal, `onech aiapps experiment init` seeds `variants.yaml` with a 2–4 candidate shortlist restricted exclusively to **AWS Bedrock models and inference profiles** available in `aiapps.region` and allowed by `policy.yaml`:

- **External Pareto priors:** Public cost-vs-accuracy agent benchmarks (such as Princeton's Holistic Agent Leaderboard, HAL, and harness-aware evaluations), filtered to Bedrock-hosted model families, showing that simpler scaffolds paired with mid-tier models frequently sit on the Pareto frontier while flagship models with high reasoning effort cost 10–100× more for equal or lower accuracy.
- **1CloudHub Pareto benchmark registry (`priors.yaml`):** A 1CloudHub-maintained registry mapping `(recipe, language, bedrock_model_id, harness)` to measured `(accuracy, cost_per_unit, p95_ms)`, seeded primarily from **1CloudHub's own synthetic and public ASEAN benchmark corpus** (plus strictly opt-in, anonymized aggregates where ≥3 customers participate — never assuming BFSI telemetry). The open-source CLI ships with a working public baseline; 1CloudHub engagements inject the latest shortlist into the customer's `variants.yaml` with zero post-handover runtime dependency on 1CloudHub endpoints.
- **Adaptive search over brute-force grids:** When tuning prompts or retrieval/tool harnesses, `onech aiapps experiment optimize` uses adaptive search (Bedrock Advanced Prompt Optimization, `strands-evals optimize`, or optional DSPy/GEPA adapters targeting Bedrock) on train/dev splits rather than exhaustive grids.
- **Opt-in cost-aware routing and cascades (Phase 2/3):** For mixed-difficulty workloads where a single static model is over-provisioned, a recipe may opt into difficulty-based routing or confidence-threshold escalation across Bedrock model tiers (e.g., Nova Lite/Pro → Claude Sonnet 5, following RouteLLM / cascade patterns) to send simple queries to cheaper Bedrock models and escalate hard or low-confidence cases. Routing is allowed only within `policy.yaml` residency rules (automatically disabled under `data_residency: region_only` unless a compliant in-region small model is verified in `regions/<region>.json`), must pass per-tier eval gates, and logs the chosen tier per `trace_id`.

**Cadenced production-data feedback and re-evaluation loop**

Beyond one-off pre-deploy experiments, every production deployment runs a scheduled re-evaluation loop on actual production data, configured in `onech.yaml` (`evals.cadence: weekly | monthly`; default `monthly`, or `weekly` for high-volume and regulated apps, plus on-demand triggers on drift or cost-budget alerts):

1. **Harvest and stratify (in-account, PII-redacted, replay buffer):** Draws a tenant-scoped production batch combining Tier 2 adjudicated `hitl` / `erp_confirmed` corrections, Tier 3 SME critiques, and a stratified sample from a dedicated KMS-encrypted, short-TTL replay buffer (explicitly wired into `delete_subject()`, since `trace_snapshot` stores metadata only). Tier 1 raw thumbs never become labels; they only raise alerts or route traces into SME review. Activation requires verified `≥ 99%` ASEAN PII redaction recall on the tenant's languages.
2. **Shadow / batch replay (residency-filtered):** Replays the production batch against the active `(bedrock_model_id, harness)` and the top 1–2 cheaper or newer Bedrock Pareto candidates from `priors.yaml` that strictly pass `policy.yaml` residency rules (hard-failing if any candidate uses `global.*` or an unapproved `apac.*` geo profile) inside the customer's AWS account (budget-capped via AWS Budgets, zero impact on live user traffic).
3. **Drift and Pareto report (`evals/cadence-report.json`):** Reports aggregate metrics and opaque `trace_id` references only (zero raw or redacted production payloads ever written to Git) — covering quality drift vs. the deployment baseline, per-language/unit regressions, cost-per-unit trend, judge calibration status (`judge_calibration.json`), and whether any Bedrock candidate strictly dominates `prod` on quality, cost or p95 latency (paired 95% CI).
4. **PR-only promotion:** The scheduled loop never auto-switches a production model or prompt. If a candidate dominates `prod` or drift breaches the deal threshold, it opens a human-reviewed PR (`evals/cadence-report.json` / `promote` — any new golden cases require human PII sign-off inside the AWS account before entering `evals/candidates.yaml`) that must pass Step 3a (`onech aiapps gate --mode pr` & `--mode deploy`), the blind held-out set and change-control approval (two approvers for regulated tenants).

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
- **Accessibility:** axe-core with Playwright at WCAG 2.2 AA on the widget and `shadcn/ui` screens (per `docs/ux-spec.md`). It runs in each state: open, streaming, citations expanded, handoff, offline, and the consent notice.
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
| LLM and agent | garak, PyRIT; promptfoo optional and pinned (suite below) | Smoke on PR, full nightly, extended at release | Attack success rate within threshold and not above baseline; zero canary leaks |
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

## Enterprise hardening

`hardened: true` is an overlay on the strict stack for banks and regulated enterprises, switched on in week 1. It can't be retrofitted, because vector-store and database encryption keys are fixed at creation. One green and two red teams reviewed it; the decisions below are 1CloudHub's.

**Decisions**

| Topic | Decision |
| --- | --- |
| Models | Per-customer choice, documented in the deal. In-region Claude Sonnet 5 is the default; any cross-region profile needs a customer-signed transfer assessment and is allowed by an explicit account policy, otherwise blocked. The Nova Pro judge (apac.amazon.nova-pro-v1:0) and Standard-tier Guardrails (apac.guardrail.v1:0) use the APAC geo profile only when policy.yaml geo\_allowed lists them, recorded in composition.md; otherwise Classic-tier Guardrails (EN/FR/ES) and the language gap stated. AgentCore Evaluations built-in evaluators route globally, so hardened tenants use custom evaluators only |
| Indonesian banks | Out of scope, with the Indonesian public sector (confirmed 22 Nov 2026: POJK 11/2022 Art 35/36/39 keeps bank data centre, DR and transaction processing in Indonesia, offshore only with an OJK permit; GR 71/2019 keeps public-scope data in Indonesia) |
| 1CloudHub support access | Just-in-time only: no standing access, customer-approved time-boxed sessions, recorded, metadata only |
| Internet egress | Network construct, network.egress: customer\_inspection\_vpc or network\_firewall (nat refused). Allow-list: IdP JWKS, Cognito, the SAP host (only when sap is activated) and approved APIs; Bedrock and other AWS services only via VPC endpoints |
| Prompt and response logs | Guardrail-redacted copy plus hashes, governance-mode lock, 90-day retention, erasable on request by crypto-shredding (the locked copy holds ciphertext only) |
| User identity | Flag: Cognito federated by default; direct Entra or OIDC to the bank's IdP (oidc\_direct\_api with PKCE, a first-class mode); local users off |
| Releases | Customer pulls signed releases through its own pipeline; critical fixes within 72 hours; N-1 support |
| Recovery | RPO 15 min / RTO 4 h in the configured region; vectors re-ingested from source; chat memory may be lost; classed non-critical with a manual fallback |
| Encryption keys | Customer-owned KMS keys, per data domain (data, AI, logs, audit, secrets); 1CloudHub roles can't decrypt; crypto-shred for deletion |
| Network and security services | Use the customer's shared VPC endpoints, GuardDuty and Security Hub when present; deploy the SDK's own set only when missing |

**Controls built in when `hardened: true`**

- **Network:** private subnets in 3 AZs, VPC endpoints only for activated services (Bedrock runtime and agent runtime, AgentCore, ECR, Logs, KMS, Secrets Manager, STS, Step Functions, Textract, S3), AgentCore Runtime in VPC mode, private API Gateway for internal apps, WAF on every public endpoint, flow logs, and an account policy blocking new NAT or internet gateways. Egress follows `network.egress` (`customer_inspection_vpc` or `network_firewall`) and allows only the IdP JWKS endpoint, Cognito, the SAP host (when `sap` is activated) and the in-region Databricks PrivateLink endpoint (when `databricks` is activated); Bedrock and other AWS services are reached through VPC endpoints.
- **Residency enforcement:** a policy denying cross-region inference profiles unless the customer's config allows them, plus an alarm if any call is served outside the configured region.
- **Audit:** CloudTrail with data events and log-file integrity validation (replacing the custom hash chain), Bedrock invocation logs replicated to a locked bucket in the customer's log-archive account, SIEM export through Firehose. Locked logs hold ciphertext only, under per-subject or per-domain KMS data keys, so delete\_subject erases a subject there by crypto-shredding its key. Audit records carry approver, model ID and version, guardrail version, prompt hash and tool arguments.
- **IAM:** permission boundaries on every SDK role; deploy, read-only support and break-glass roles through the customer's Identity Center; break-glass alarmed and rehearsed quarterly.
- **Supply chain:** CycloneDX SBOM, Lambda code signing, signed container images verified in the customer pipeline, pinned dependencies and model IDs.
- **AI safety:** tools run with the signed-in user's on-behalf-of token, an allow-list and per-tool parameter policy, write tools forced through human approval, a per-session spend limit, an agent kill switch, retrieved content treated as untrusted, Guardrails prompt-attack filter, and the SDK PII pattern pack (NRIC/FIN, MyKad, PhilSys, PH TIN and NIK), shared with data redaction.
- **Release gates added:** an adversarial eval suite (injection, jailbreak, data leakage, tool misuse) on every release, plus the NIST 800-53 cdk-nag pack.
- **Evidence pack:** control mapping to MAS TRM and AI Risk Management guidelines, BNM RMiT, BSP IT-risk and outsourcing rules (BSP 1137; BSP 1140 cloud clauses to verify), PDPA (SG, MY, PH), ISO 27001 and SOC 2; third-party register entry and sub-processor list; data erasure map; incident runbook with 1CloudHub notifying the customer within 30 minutes; a model risk pack per release; the Malaysia transfer pack (Singapore TIA template, ASEAN Model Clauses DPA template, transfer-record export in composition.md); BNM RMiT Appendix 10 control mapping; a MAS AI RM inventory and materiality record (due Oct 2027) and third-party AI testing evidence (Oct 2028).

**Regulators (verified 22 Nov 2026).** For BFSI tenants in all four countries, global and cross-region inference is off by default; turning it on needs a documented assessment (a TIA in Malaysia; for Indonesian banks it is prohibited without an OJK permit). SG, MY and ID have no AI-specific residency rule: global LLM inference is offshore processing under ordinary transfer rules.

| Country | Rule | What the SDK does |
| --- | --- | --- |
| MY | PDPA (Amendment) 2024: whitelist removed 1 Apr 2025; DPO, breach notification and portability from 1 Jun 2025. Cross-Border Transfer Guidelines (29 Apr 2025): a legal basis by TIA (valid up to 3 years), contractual clauses (ASEAN Model Clauses) or BCRs, plus a transfer record | Ships a Singapore TIA template, an ASEAN Model Clauses DPA template and a transfer-record export in composition.md |
| MY banks | BNM RMiT (revised 25 Sep 2026): 10.50 cloud risk assessment incl. location; 10.51 Appendix 10 controls for critical systems on public cloud; 10.52 the bank keeps data and key control; 17.1 consult BNM before the first critical public-cloud adoption (Appendix 7 risk report, readiness, third-party review); 17.2 notify afterwards | Appendix 10 control mapping in the evidence pack; customer-managed KMS; lead time for the 17.1 consultation in the plan. Effective date to confirm with BNM |
| ID | GR 33/2026 (PDP implementing rules), effective 16 Jan 2027: adequacy, then safeguards, then consent; the PDP agency (Lembaga) is not formed, so routine transfers have no workable basis. GR 71/2019: public-scope systems keep data in Indonesia. POJK 11/2022 Art 35/36/39: bank data centre, DR and transaction processing in Indonesia; offshore only with an OJK permit for six listed system types | Indonesian banks and public sector out of scope; compose flags Indonesian non-bank personal data from 16 Jan 2027 |
| PH | DPA s21: accountability stays with the PH company; NPC Advisory 2024-01 model clauses are voluntary; no localisation. BSP Circular 1137: outsourcing materiality assessment, no outsourcing of core banking | Materiality and accountability records in the evidence pack; BSP 1140 cloud clauses and notification timing to verify |
| SG | MAS Notice 658 and Guidelines on Outsourcing (Banks) from 11 Dec 2024: register, half-yearly submission, audit. MAS Guidelines on AI Risk Management (published 7 Oct 2026): governance, AI inventory and materiality from 7 Oct 2027; lifecycle and third-party AI controls from 7 Oct 2028 | Outsourcing register entry; AI inventory and materiality record (Oct 2027); third-party AI testing evidence (Oct 2028). TRM 2021 clause numbers and PDPA s26 details to verify |

**Cost and effort**

- About US$450–1,200 a month per hardened customer on top of strict, mostly VPC endpoints, firewall, data events and security services; less where the customer's shared services are reused. One-off pen-test around SGD 10–25k.
- First hardened customer: +3–5 weeks to build the blueprint, as a separate track from the v0.1 build plan. Each later one: +1–1.5 weeks, mostly landing-zone integration and change boards. Book the pen-test in week 1 (2–4 weeks lead time).
- Capacity: a 2–3 engineer platform team supports roughly 8–12 hardened customers; gate sales on that ratio.

**Still to confirm before customer material:** VPC endpoint list and prices in ap-southeast-1, Object Lock as a Bedrock log destination, BNM and OJK incident timelines, the BNM RMiT effective date, BSP 1140 cloud clauses and notification timing, MAS TRM 2021 clause numbers and PDPA s26 details.

## Build plan

&#91;embedded content: v0.1 build plan · 7 weeks, 1 release gate\]

### Phases

The spec describes the full SDK. It is built in three phases, so the parts with proven reuse ship first and each later part waits for evidence. A 22 Nov 2026 review found 17 features rebuilt 95 times across 15 repos, and found that AWS's own templates (the IDP Accelerator, FAST, GenU, AgentCore) cover about 55–65% of the spec. So Phase 1 builds on those templates rather than replacing them.

| Phase | Scope | Gate to start | Done when |
| --- | --- | --- | --- |
| 1 Lean core (agent-parallel Tracks A/B/C, ~4–5 weeks) | Thin Python runtime (`onech-aiapps`, with optional extras `[db]`, `[docai]`, `[excel]`, `[sap]`, `[pii]`) and separate CLI package (`onech-aiapps-cli`): `db` (RDS PG 18.3-R2 + Alembic + `FORCE RLS` + `tenant_scope`), `tenancy`, `api`, `auth` (Cognito by default), `storage` (anti-recursion guards), audit, records list and export, `llm` with budgets/per-run caps and token tracking, `docai` (textract \| vision\_llm), `hitl`, `jobs` (bounded `StepEnvelope` DAG + circuit breakers), `sap`, `evals` gate. Split SEA PII pack, template Excel, residency/region gate, and scope refusal gate (exit `10` for cyclic/ill-defined workflows). CLI: `discover`, `compose` (`deps.json`, `onech.state/1`), `pricing sync`, `preflight`, `validate`, `generate`, `eject`, `gate --mode pr\|deploy`, `doctor`, `deploy`. Static schema-driven `onech Blueprint` UI (zero backend). jsii-safe Python CDK constructs (`Solution` + default pooled `ControlPlane`) over the IDP Accelerator. The `doc-ai-erp` recipe. Standard, budget and strict profiles; `pooled` tenancy default (+ `single` opt-in); secrets, licence, tenant-isolation and IaC gates; AGENTS.md | Gate 0 | One existing Doc-AI repo ported (≤ 50% hand-written); the Phase 1 review passes after 3 deals |
| 2 Widen | `agents` (on FAST); `data-chat`, `website-chatbot` (after the Amazon Quick evaluation) and `rag-helpdesk` recipes; `feedback`; the development loop with Pareto priors (`priors.yaml`), cadenced production-data re-evaluation and opt-in Bedrock routing/cascades; hosted shared authoring workspace (customer + 1CloudHub); runtime config; `kpi`; `multi_company` tenancy (customer account); `data` with dlt and Databricks (`delta_sharing` / SQL Warehouse) connectors; the `[voice]` extra; a fixed-price AWS Marketplace listing | Phase 1 review passed; each recipe or module needed by 3 customer groups | Each item passes its acceptance criteria below |
| 3 Platform | jsii TypeScript constructs and the TypeScript runtime; UI and chat-widget packages (the five-package split); `ontology`; `byoa: true` customer-account Data Plane linking; the hardened overlay and evidence pack; the SDK feedback loop; MCP mode and the agent eval harness; `reconcile`, `kyc` and `sap-agent` recipes | Per item: 3 customer groups, a TypeScript customer project, or a signed regulated customer (for hardened) | Each item passes its acceptance criteria below |

**Phase 1 review** (after 3 deals, decision after 5):

- Presales effort: 25 days or fewer by deal 3, 20 or fewer by deal 5. Above 35 at deal 3, shrink the SDK back to a template repo.
- App-layer delivery hours at least 30% below the pre-SDK baseline for the same family, with ERP-side work excluded.
- Hand-written app-layer code at most 50% on each port, measured once per port as an acceptance check, not tracked as a KPI.
- SDK upkeep under 20% of one engineer.
- Coding agents scaffold a recipe project unaided in at least 70% of tasks; otherwise cut the agent-tooling work.

The seven-week sequence below is the full plan. Under phased delivery each item moves to the phase in the table above: the jsii base (W1) and the TypeScript runtime (W2) move to Phase 3; W5 and W6 move to Phase 2, except `ontology`, which moves to Phase 3. The acceptance criteria further down apply in the phase that builds each item.

1. W1 Foundations: monorepo (`packages/aiapps` + `packages/aiapps-cli`), CI, internal package mirror; region & pricing snapshots and validator; `db` (`FORCE RLS` + Alembic), `tenancy`, `api`, `auth`; contracts/ (JSON Schema, OpenAPI, `step.schema.json`, `onech.state/1`); jsii CDK base (Phase 1 Python jsii-safe; Phase 3 TypeScript + jsii); `onech aiapps compose`, `discover`, `deps`, `validate` and `doctor`.
2. W2 Storage and UI shell: `storage` (anti-recursion prefix/tag guards), S3 events, audit; records list and export; `onech aiapps preflight` and `gate`; static `onech Blueprint` (`shadcn/ui` + Hexel); `onech Desk` UI pkg and `@onech/aiapps` TypeScript runtime (Phase 3); `kpi` (Phase 2).
3. W3 LLM layer: `llm` (converse, extract, prompts, budgets, per-run caps, server-side quota); `docai` with Textract and vision\_llm, document sets and template Excel; runtime config with its publish gate (Phase 2); `evals` with per-deal gates; TypeScript `llm`, `hitl`, `jobs` and `feedback.record` (Phase 3).
4. W4 Workflow and Doc-AI: `jobs` (`StepEnvelope`, `@jobs.step`, loop circuit breakers) and `hitl` with the review editor; `sap` (ecc\_btp\_proxy, s4\_odata and b1; prefill and post; read\_po and lookups); `ControlPlane` (pooled default); `onech aiapps generate`, `deploy`, and `eject`; `doc-ai-erp` recipe.
5. W5 Agents and chat: `agents` (AG-UI, kb and sql tools, turn/tool/loop caps); chat widget and `ChatEdge`; `feedback`; `website-chatbot` and `data-chat` recipes.
6. W6 Data and ontology: `data`, `ontology`, `DataPipeline` and `OntologyStore`; `multi_company` tenancy (customer account).
7. W7 Harden and pilot: nightly stacks, all gates (L0–L5) clean, SnapStart `python3.14` verification, one live Doc-AI repo ported.

The hardened blueprint and `byoa: true` cross-account Data Plane linking are separate tracks, not part of these seven weeks. Two platform engineers with coding agents. The seven weeks include the jsii, TypeScript runtime and multi\_company work and are to be re-baselined after W1. Each week ends with a tagged pre-release so recipes can start before week 7. The SDK targets the app layer: ERP-side work (ABAP, BTP) is outside SDK savings and is scoped in the SOW.

**Acceptance criteria (by phase)**

- [ ] **[P1]** `doc-ai-erp` recipe generates, deploys and passes its production-tier golden set on the 95% CI lower bound (`website-chatbot` and `data-chat` in **[P2]**)
- [ ] **[P1]** Core Phase 1 features available from `onech-aiapps` + `onech-aiapps-cli`, each with L0–L5b tests (all 17 features across **[P2–P3]**)
- [ ] **[P1]** Standard, budget and strict stacks deploy nightly from a clean account in the default region (ap-southeast-1) in under 30 minutes
- [ ] **[P1]** All quality gates green; no cdk-nag or cfn-guard finding without a documented suppression
- [ ] **[P1]** One existing Doc-AI customer repo ported onto the SDK with **50% or less** hand-written app-layer code (ERP-side ABAP and BTP work excluded); a one-off port acceptance measure, not a coverage KPI
- [ ] **[P1]** AGENTS.md lets a coding agent scaffold a new recipe project without help (≥ 70% unaided)
- [ ] **[P2]** Data: a `sources.yaml` source and a landing batch run through `DataPipeline` with a run manifest, lineage IDs and PII redacted; `delete_subject` passes its nightly test, including crypto-shredding of locked logs (redesigned with envelope encryption + mutable DEK store for 72 h UU PDP SLA)
- [ ] **[P3]** Ontology: a customer `ontology.yaml` compiles to `ontology.lock.json`, RLS and view migrations, KB filters and `ontology.osi.yaml`; the drift (against ephemeral migrated Postgres) and golden-query gates pass in CI
- [ ] **[P2]** Feedback: thumbs, reasons and `hitl` corrections land in `feedback_event` with tiers enforced; `evals/candidates.yaml` and `judge_calibration.json` are produced, and promotion runs only through a CODEOWNERS-approved PR
- [ ] **[P3]** TypeScript: `@onech/aiapps` and the jsii CDK package (npm and PyPI) pass the same contract suites as the Python runtime
- [ ] **[P1]** Tenancy: pooled `ControlPlane` + `FORCE RLS` passes the tenant isolation gate and the cross-tenant suite

## Recipe 1: branded website chatbot (Phase 2)

> **Phase note:** Deferred to **Phase 2** (after Phase 1 `doc-ai-erp` review and Amazon Quick evaluation); `@onech/aiapps-chat-widget` moves to **Phase 3** (or ships inline in the recipe until 3 customer groups need the standalone package). Retained here as the full reference design for the presales chatbot demo.

### Goal and scope

The demo proves that 1CloudHub can drop a chatbot onto a customer's real website in their brand colours, answering from their own public content with citations, in 2–3 build days. It runs single-tenant in the configured region (default ap-southeast-1) in a 1CloudHub sandbox account, and moves to a customer account unchanged.

**In scope**

- Vercel AI SDK + `shadcn/ui` AI Elements widget loaded by one script tag, white-label themed from a per-customer `customer.json`
- Strands agent on AgentCore Runtime (AG-UI protocol), answering from a Bedrock Knowledge Base built by crawling the customer's public site
- Citation chips that link back to the source page
- Thumbs up or down with a reason code and a recorded consent notice, feeding `onech.aiapps.feedback`
- Anonymous visitors with short-lived session tokens, rate limits and Bedrock Guardrails
- One CDK app that deploys everything; a second theme to show a re-brand in under an hour

**Out of scope for the demo**

- Human handoff and WhatsApp: the demo stubs handoff as a "Talk to a person" tool that returns a contact link. The recipe supports `handoff: none | email | chatwoot | connect`; Chatwoot stays out of the demo, and Amazon Connect is the AWS-native option.
- Authenticated users, SSO and admin screens
- Analytics dashboards beyond CloudWatch logs

**Success criteria**

- [ ] Widget matches the customer's colours, font and logo with no third-party branding visible
- [ ] At least 20 golden questions per language in use (POC tier: reported, not gating), each answered correctly with at least one citation (target ≥ 90%, reported with its 95% interval; a production go-live needs ≥ 100 items per language, run K ≥ 3 times and gated on the Wilson 95% CI lower bound)
- [ ] First token in under 3 seconds at p95 from a Singapore browser
- [ ] Re-brand to a second customer by editing `customer.json` and redeploying, in under 1 hour
- [ ] `cdk deploy` from a clean account in under 30 minutes

`deflection_rate` = conversations resolved without handoff ÷ total conversations. It is always shown beside its counter-metric, repeat contacts (the same visitor coming back on the same topic), so blocking handoff can't inflate it.

### Architecture

&#91;embedded content: website chatbot flow · 6 components\]

Dev and the demo run in a 1CloudHub sandbox account; each customer deployment runs in one customer account in the configured region (default ap-southeast-1); the UI layer uses MIT/Apache-2.0 source-copied `shadcn/ui` + Vercel AI Elements (`@ai-sdk/react`), so there is no extra server to run.

### Repo layout

The customer repo is generated from the SDK's `recipes/website-chatbot` with `copier copy`, one customer per repo. Python for the agent and infrastructure; the widget is the `@onech/aiapps-chat-widget` package, configured rather than forked. `infra/app.py` holds one `Solution(...)`, and the model choice lives in `onech.yaml`.

```
acme-chatbot/                # generated by copier copy recipes/website-chatbot
├─ AGENTS.md                 # managed block indexing the SDK docs, plus repo rules
├─ onech.yaml                # resolved config from compose: profile, models, handoff
├─ customer.json             # theme + copy + KB sources + limits
├─ themes/demo-b.json        # second theme for the re-brand demo
├─ agent/                    # Strands agent for AgentCore Runtime (onech.aiapps.agents)
│  ├─ app.py                 # AG-UI entrypoint
│  ├─ tools.py               # kb_search, talk_to_person
│  └─ prompts.py
├─ widget/i18n/*.json        # string overrides for en, ms, id, tl, th, zh
├─ infra/app.py              # one Solution(self, "acme"), reading onech.yaml
├─ evals/acme.golden.yaml    # ≥ 20 per language (POC), ≥ 100 for production, + source URLs
├─ .copier-answers.yml       # lets copier update pull in later SDK releases
└─ demo/index.html           # mock customer page that embeds the widget
```

Tooling: uv for Python, pnpm for the widget, `cdk-nag` in CI; CI runs `onech aiapps gate`.

### Theme config

Everything customer-specific lives in one `customer.json`; the widget build and the CDK stack both read it, so a re-brand is an edit and a redeploy, never a code change.

```json
{
  "id": "acme",
  "brand": {
    "name": "Acme Assist",
    "logo": "https://www.acme.com/logo.svg",
    "colors": { "primary": "#0B3D91", "onPrimary": "#FFFFFF", "accent": "#FFB300",
                "surface": "#FFFFFF", "text": "#1A1A1A", "userBubble": "#E8EEF9" },
    "font": { "family": "Inter", "url": "https://fonts.googleapis.com/css2?family=Inter:wght@400;600" },
    "radius": 16,
    "launcher": { "position": "bottom-right", "icon": "chat" }
  },
  "copy": { "greeting": "Hi! Ask me about Acme products and orders.", "placeholder": "Type your question",
            "languages": ["en", "ms"] },
  "knowledge": { "seedUrls": ["https://www.acme.com/"], "include": ["/help/*", "/products/*"],
                 "exclude": ["/careers/*"], "s3Docs": "s3://acme-kb-docs/", "syncCron": "0 18 * * ? *" },
  "limits": { "messagesPerSession": 30, "sessionsPerIpPerHour": 20 },
  "allowedOrigins": ["https://www.acme.com", "https://staging.acme.com"],
  "handoff": { "label": "Talk to a person", "url": "https://www.acme.com/contact" }
}
```

The widget package's `theme.ts` maps `customer.json` directly onto `docs/ux-spec.md` CSS custom properties inside the Shadow DOM with no forked UI code:

| `customer.json` | `shadcn/ui` + AI Elements token mapping |
| --- | --- |
| `colors.primary`, `onPrimary` | `--ds-primary`, `--ds-primary-fg` (asymmetric beveled Send CTA & launcher) |
| `colors.userBubble`, `text` | `--ds-subtle`, `--ds-ink` (user message surface) |
| `font`, `radius`, `surface` | `font-family`, `--b` bevel scale (or customer radius override), `--ds-surface` |
| `name`, `logo` | White-label widget header & optional Hexel AI streaming indicator |
| `accent` and hover states | `--ds-sky-bg`, `--ds-sky-fg`, `--ds-sky-bd` (citations & focus ring) |
| `copy.*` | Welcome prompt, `PromptInput` placeholder, `i18n/<lang>.json` pack |

The launcher button and panel are plain DOM owned by `loader.ts`, styled from the same tokens as CSS variables. The build refuses a theme whose text-on-primary contrast is below 4.5:1 (WCAG AA).

### AgentCore agent

One Strands agent, deployed to AgentCore Runtime with the AG-UI protocol, does all the thinking: it retrieves from the Knowledge Base, answers with citations, and offers a human when it can't answer.

**Entrypoint (`agent/app.py`)**

- Scaffold with the AgentCore CLI (`agentcore create`, Strands template), serving AG-UI over SSE at `/invocations`
- Inbound auth: AgentCore custom JWT authorizer pointed at the demo's Cognito user pool discovery URL, allowed client = the widget's session client
- Session id from the AG-UI `threadId`; short-term history in AgentCore Memory, 24-hour expiry

**Tools (`agent/tools.py`)**

| Tool | What it does | Returns |
| --- | --- | --- |
| `kb_search(query, lang)` | Bedrock Agent Runtime `Retrieve` on the customer's KB, top 6 chunks | chunk text + source URL + page title |
| `talk_to_person()` | Demo stub for handoff; production uses the configured handoff (email, chatwoot or connect) | `handoff.label` + `handoff.url` from `customer.json` |

Citations: after the answer streams, the agent emits an AG-UI custom event `citations` with the URLs it used; the widget renders them as chips under the message.

**Prompt rules (`agent/prompts.py`)**

- Answer only from `kb_search` results; if nothing relevant comes back, say so and offer `talk_to_person`
- Reply in the visitor's language when it is in `copy.languages`, else English
- Never quote prices, stock or order status unless the retrieved page states them
- Brand voice and assistant name come from `customer.json`

**Model and guardrails**

- Model choice lives in `onech.yaml` (`llm.models.chat`), resolved by compose. Demo default on the standard profile: a fast Claude model (e.g. Haiku 5.5, which is global-only from Singapore) via global cross-region inference, recorded in `composition.md`; `strict` customers get in-region Claude Sonnet 5
- One Bedrock Guardrail attached to the model call: contextual grounding check, PII masking (emails, phone numbers, and the SDK PII pattern pack: NRIC/FIN, MyKad, PhilSys, PH TIN, NIK), and denied topics (legal, medical, competitor comparisons). From Singapore the grounding check covers EN/FR/ES only; Standard tier (apac.guardrail.v1:0) carries content filters and denied topics into MS, ID, TL and TH, and Classic tier stays EN/FR/ES
- Hard caps: 1,024 output tokens per reply, 3 tool calls per turn

### Knowledge base and ingestion

One Bedrock Knowledge Base per customer, on S3 Vectors, fed by two data sources and synced nightly.

- **Web crawler data source:** seed URLs plus include/exclude patterns from `customer.json`, scoped to the customer's domain, respecting robots.txt. Crawled content is public and is not PII-redacted.
- **S3 data source:** PDFs and Word files (FAQs, brochures, policies) dropped into the customer's docs bucket.
- **Embedding model:** Cohere Embed Multilingual v3 (`cohere.embed-multilingual-v3`), which runs in-region in ap-southeast-1 (preflight checks it in any other configured region). It is fixed per KB, because changing it means a full re-index.
- **Chunking:** hierarchical (parent \~1,500 tokens, child \~300) so answers cite the right section of long pages.
- **Metadata:** source URL, page title and language on each chunk, used for citation chips and language filtering.
- **Sync:** an EventBridge schedule runs `StartIngestionJob` at the time in `syncCron`; a failed sync alarms to the delivery channel.

CDK: `Knowledge` construct in `onech-aiapps-cdk` (KB + data sources + vector bucket + schedule), one per customer stack.

### Widget integration

The customer adds one line to their site; everything else is loaded from the customer's own CloudFront distribution.

```html
<script src="https://chat.acme.com/aiapps-chat.js" data-customer="acme" async></script>
```

1. `loader.ts` reads the built-in theme for `acme`, injects the launcher button and a Shadow DOM panel, and lazy-loads the `@ai-sdk/react` + AI Elements bundle on first click.
2. On open it calls `POST /session` and gets a short-lived token and a `threadId`.
3. The AI SDK transport sends each message through `agui.ts`, which posts an AG-UI run to the AgentCore endpoint with the token.
4. Streamed text events render as they arrive; the `citations` custom event becomes chips under the reply; a `talk_to_person` result renders as a button.
5. Each answer shows thumbs up and down; a thumbs-down asks for a reason code. A consent notice is shown and recorded before any comment is captured. Signals go to `feedback.record()` with the answer's `trace_id`.
6. Strings come from `i18n/<lang>.json`, chosen from the browser language within `copy.languages`.

Build: Vite library mode, one loader under 30 KB gzipped (AI Elements chat bundle lazy-loaded on first open, < 150 KB gzipped total). Works on mobile, with a full-screen panel below 640 px.

### Security for anonymous visitors

Visitors never sign in, so every protection sits on the session endpoint and the edge.

| Control | How |
| --- | --- |
| Session tokens | `POST /session` (Lambda) gets a Cognito client-credentials access token with scope `chat/invoke`, 15-minute expiry, and returns it with a new `threadId`. The token never carries user data. |
| Agent auth | AgentCore custom JWT authorizer checks issuer, audience and the `chat/invoke` scope; anything else is rejected before the agent runs. |
| Origin lock | CORS and an AWS WAF rule allow only `allowedOrigins` from `customer.json`. |
| Rate limits | WAF rate-based rule on `/session` (`sessionsPerIpPerHour`); the agent enforces `messagesPerSession`. |
| Bots | WAF Bot Control (common) plus a CAPTCHA challenge on `/session` after the rate threshold. |
| Content safety | Bedrock Guardrail on every model call: grounding check, PII masking, denied topics. |
| Logging | Prompt content capture off in traces; transcripts stored only if the customer opts in, with 90-day retention (configurable) and a KMS key. |

What goes into the customer contract: on the standard profile, model inference may route outside the configured region (default ap-southeast-1), through Claude global cross-region inference. This exception is recorded in `composition.md` and accepted at compose time; stored data stays in the configured region. `strict` customers get in-region models only.

### Recipe build plan and demo script

The recipe is built in 3 days, during week 5 of the SDK plan (W5 Agents and chat), on top of the packages already in place.

1. **Day 1:** Copier template; `Knowledge` stack crawling the demo customer's site; `kb_search` tool; agent answering in the AgentCore dev loop with citations.
2. **Day 2:** `@onech/aiapps-chat-widget` with Vercel AI SDK + `shadcn/ui` AI Elements, theme mapping from `customer.json`, AG-UI client, `/session` endpoint, WAF rules.
3. **Day 3:** golden set of at least 20 questions per language (POC tier), targeting ≥ 90% and reported with its 95% interval, a second customer theme, `demo/index.html`, and a clean-account `cdk deploy` rehearsal.

**Demo script (10 minutes)**

1. Open the mock customer page in their brand; open the chat and ask three real questions from their site; click a citation to show the source page.
2. Ask something not on the site; show the honest "I don't know" and the "Talk to a person" button.
3. Switch to Bahasa Melayu and ask again.
4. Edit `customer.json` to a second brand, redeploy, and reload to show the re-brand.
5. Close on the one-line embed and the single-tenant deployment in the customer's own AWS account.
