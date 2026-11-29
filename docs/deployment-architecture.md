# `onech-aiapps` Deployment Architecture

This document defines the end-to-end deployment architecture for every component of `onech-aiapps`, aligned with [spec.md](spec.md), [roadmap.md](roadmap.md), [versions.md](versions.md), [verified-facts.md](verified-facts.md), and [decisions/0001-pooled-control-plane-default.md](../decisions/0001-pooled-control-plane-default.md).

---

## 1. Macro Topology: Two Deployment Planes

`onech-aiapps` operates across **two isolated deployment planes**, with a **pooled `ControlPlane` by default** and flexible Data Plane placement (pooled multi-tenant or customer-account BYOA / dedicated single-tenant):

1. **Plane A — 1CloudHub Platform & Pooled Control Plane (`ap-southeast-1`)**: Builds, signs, tests, and publishes the SDK packages and Copier recipes, and runs the **default pooled `ControlPlane`** (tenant registry, audited onboarding, Entra/IdP tenant routing, cross-tenant metering & quota enforcement, and BYOA account linking).
2. **Plane B — Data Plane (`ap-southeast-1` default)**: Hosts the application workloads exclusively via AWS managed services through the top-level `Solution` CDK construct. Runs either as a **1CloudHub-hosted pooled Data Plane** (`FORCE RLS`, per-tenant S3 prefix + KMS context) or in a **customer's own AWS account** (`byoa: true` linked to the pooled Control Plane, or standalone `single` / `multi_company` opt-in).

```mermaid
flowchart TB
  subgraph PlaneA["Plane A: 1CloudHub Platform & Pooled Control Plane (ap-southeast-1)"]
    Mono["Monorepo (onech-aiapps)<br/>uv + pnpm + release-please"]
    CA["AWS CodeArtifact<br/>PyPI + npm Mirror & Private Registry"]
    CP["Pooled ControlPlane (Default)<br/>Tenant Registry, Onboarding, Metering, Quotas"]
    Sandbox["Ephemeral Sandbox Accounts<br/>Nightly L6/L7 Deploys + TTL + Budget Alarm"]
    Triage["SDK Feedback Triage (Opt-in)<br/>Private Repo / S3 Drop -> Athena/DuckDB"]
    Mono -->|"Signed Wheels, Tarballs, SBOMs"| CA
    Mono -->|"Nightly Standard/Budget/Strict/Hardened"| Sandbox
  end

  subgraph PlaneB["Plane B: Data Plane (Pooled Default or Customer BYOA Account, ap-southeast-1)"]
    CustRepo["Solution Private Repo<br/>(Generated via Copier)"]
    CustCI["CI/CD<br/>(GitHub Actions OIDC / CodePipeline)"]
    Preflight["Ephemeral VPC Probe Stack<br/>(onech aiapps preflight)"]
    Solution["CDK Solution Data Plane<br/>(FORCE RLS + Per-Tenant KMS + Activated Constructs)"]
    LogArch["Log Archive Account<br/>(Object Lock + CMK, Hardened)"]

    CA -.->|"Pinned Deps Pull"| CustCI
    CP -->|"Tenant Routing, Metering & Quotas"| Solution
    CustRepo --> CustCI
    CustCI -->|"Step 0"| Preflight
    CustCI -->|"JIT IAM Role + Approved Changeset"| Solution
    Solution -->|"Bedrock Logs & CloudTrail"| LogArch
  end

  CustRepo -.->|"Human-Approved PR / File (Opt-in)"| Triage
```

> **Nothing without a requirement**: `Solution(self, id)` reads `onech.yaml` and `deps.json` and synthesises **only** the CDK constructs, VPC endpoints, IAM grants, secrets, and extras activated by a verified requirement. An orphan check in `onech aiapps gate` fails the build if any synthesised resource lacks a provenance path back to `requirements.yaml`.

---

## 2. Plane A: SDK Platform, Packages & Distribution Architecture

### 2.1 The Five Published Packages + Recipes

| Component | Build & Packaging | Registry / Distribution | Deployment Target & Runtime Constraints | Phase |
| --- | --- | --- | --- | --- |
| **`onech-aiapps`** (Python runtime + CLI) | `uv` workspace; wheel bundles version-matched `_docs/` and `py.typed`. Locked to Python `3.14.10`. | AWS CodeArtifact (`ap-southeast-1`) + public PyPI (Apache-2.0) for zero lock-in. | **Runtime**: Packaged into AWS Lambda (`python3.14`, SnapStart) layers/zips and AgentCore Runtime containers. Extras (`[agents]`, `[docai]`, `[voice]`, `[sap]`, `[data]`, `[connectors]`, `[ontology]`) installed only when activated. **CLI**: Runs strictly on dev workstations / CI runners / MCP host. Exits `12` if invoked inside Lambda/ECS; bundle lint blocks CLI in deployment assets. | Phase 1 |
| **`@onech/aiapps`** (Thin TS runtime) | `pnpm` workspace, TypeScript `6.0.3`, types generated from `contracts/`. | AWS CodeArtifact + npm. | Bundled into Node.js `24.22.3 LTS` (`nodejs24.x`) Lambdas for TypeScript builds (`config`, `llm`, `db` tenant scope, `storage`, `hitl`, `jobs`, `feedback.record`). | Phase 3 |
| **`onech-aiapps-cdk` / `@onech/aiapps-cdk`** | Phase 1: Python CDK (`aws-cdk-lib 2.278.0`) wrapping `cdklabs.genai-idp` & FAST. Phase 3: TypeScript + `jsii 6.0.25` compiled to npm & PyPI via `jsii-pacmak`. | AWS CodeArtifact + npm + PyPI. | Runs **only at build/synth time** in CI (`cdk synth` / `cdk deploy`). Emits deterministic CloudFormation templates (`cdk.out/`) verified by `cdk-nag`, `cfn-guard`, and `checkov`. | Phase 1 (Py) / Phase 3 (jsii) |
| **`@onech/aiapps-ui`** (Back-office UI) | `pnpm`, React `19.3.1`, Vite `8.3.8`, Cloudscape Design System. | AWS CodeArtifact + npm. | Built into static HTML/JS/CSS bundle in **solution CI**, deployed to S3 bucket behind CloudFront OAC (`Site` construct). Supports BYO UI over the same OpenAPI contract. | Phase 3 |
| **`@onech/aiapps-chat-widget`** | Vite library mode (`< 150 KB` gzipped), Deep Chat `2.5.1` (lazy-loaded), `@ag-ui/client`. | AWS CodeArtifact + npm. | Built with `customer.json` theme & i18n packs in CI; hosted on S3 + CloudFront (`ChatEdge` construct) and embedded via one `<script>` tag. | Phase 2/3 |
| **Copier Recipes** (`doc-ai-erp`, `website-chatbot`, `data-chat`, `reconcile`, `kyc`, `rag-helpdesk`, `sap-agent`) | Copier `9.19.1` templates in `recipes/` with managed headers and `.copier-answers.yml`. | Git tags in `onech-aiapps` repo; upgrades pulled via `copier update` + Renovate PRs. | Rendered into each solution's **private** Git repository via `onech aiapps generate --repo <url>` (public repos refused with exit `10`). | Phase 1 (`doc-ai-erp`) / Phase 2–3 (others) |

### 2.2 Supply-Chain & Vendored Deployment Mode
- **Default**: Solution CI pulls pinned, hash-verified packages from the CodeArtifact mirror (install scripts disabled; CycloneDX SBOM + `cosign` + SLSA provenance + PEP 740 attestations).
- **Regulated (`third_party_packages: deny`)**: Switches to **vendored mode**—a hash-pinned bundle with per-layer SBOM scans (catching stripped licence metadata) or generated standalone code with zero runtime `onech.*` dependency.

---

## 3. Plane B: Data Plane Runtime Architecture

The diagram below shows the full Data Plane deployment topology when all capabilities are activated. Individual stacks deploy only the subset required by `onech.yaml`.

```mermaid
flowchart TB
  subgraph Edge["Edge & Frontend Layer"]
    Visitor["Public Website Visitor"] -->|"HTTPS"| CF_Chat["CloudFront + WAF<br/>(ChatEdge: Origin Lock, Rate Limit, Bot/CAPTCHA)"]
    Staff["Back-Office User / Reviewer"] -->|"HTTPS + OIDC/Cognito"| CF_Site["CloudFront OAC + WAF<br/>(Site)"]
    CF_Chat --> S3_Widget["S3: Chat Widget JS"]
    CF_Site --> S3_Site["S3: Cloudscape UI"]
  end

  subgraph AuthLayer["Identity & Access (Auth)"]
    Cognito["Cognito User Pool<br/>(Native / Federated)"]
    Entra["Customer IdP<br/>(Entra ID / Okta OIDC)"]
    Cognito -.->|"OIDC / SAML"| Entra
  end

  subgraph VPC["Data Plane VPC (Private Subnets, 3 AZs in Hardened)"]
    APIGW["API Gateway<br/>(Public+WAF or Private VPC)"]
    SessionFn["Lambda: POST /session<br/>(15-min Cognito M2M JWT)"]
    ApiFn["Lambda: onech.aiapps.api<br/>(Python 3.14 SnapStart / Node 24)"]
    FeedbackFn["Lambda: Feedback API +<br/>EventBridge Sampler"]
    SFN["Step Functions (Workflow)<br/>Jobs + HITL waitForTaskToken"]
    Batch["ECS Fargate / AWS Batch<br/>(Long Runs / Reconcile)"]
    AgentCore["Bedrock AgentCore Runtime<br/>(Strands AG-UI SSE + Memory)"]
    DataPipe["DataPipeline<br/>(Parse, Chunk, PII Redact, Quality)"]
    DB[("Aurora PG Serverless v2 / RDS<br/>FORCE RLS, Audit, Runtime Config,<br/>Feedback, Ontology pgvector")]
    Egress["Controlled Egress<br/>(NAT | Network Firewall |<br/>Customer Inspection VPC)"]
    VPCE["VPC Interface & Gateway Endpoints<br/>(Bedrock, AgentCore, S3, KMS,<br/>Secrets, SFN, Textract, Logs, STS)"]
  end

  subgraph ManagedAI["AWS Managed AI & Storage (In-Region ap-southeast-1)"]
    S3_Data["S3 Buckets (KMS CMK)<br/>Ingest / Landing / Curated / Export"]
    Bedrock["Amazon Bedrock<br/>(Converse, Guardrails, Prompt Mgmt)"]
    KB["Bedrock Knowledge Base<br/>(S3 Vectors + Cohere Embed v3)"]
    Textract["Textract / Transcribe"]
  end

  subgraph External["External Customer Systems"]
    SAP["SAP S/4HANA OData /<br/>ECC BTP Proxy / B1"]
    ETL["Customer ETL / DMS /<br/>AppFlow / Glue Zero-ETL"]
  end

  CF_Chat --> SessionFn
  CF_Chat -->|"AG-UI SSE + JWT"| AgentCore
  CF_Site --> APIGW
  APIGW --> ApiFn
  APIGW --> FeedbackFn
  ApiFn --> DB
  ApiFn --> S3_Data
  ApiFn --> SFN
  SFN --> Textract
  SFN --> Bedrock
  SFN --> Batch
  SFN -->|"Approved Only (Idempotent)"| Egress
  AgentCore --> Bedrock
  AgentCore --> KB
  AgentCore -->|"RO Role + RLS"| DB
  ETL --> S3_Data
  S3_Data --> DataPipe
  DataPipe --> DB
  DataPipe --> KB
  Egress -->|"Allow-Listed"| SAP
  Egress -->|"JWKS Only"| Entra
  ApiFn --> VPCE
  AgentCore --> VPCE
  VPCE --> Bedrock
  VPCE --> S3_Data
```

---

## 4. Component-by-Component Deployment Architecture

### 4.1 `Network` — VPC, Endpoints & Egress Control
- **Topology**: Uses the VPC and private subnets discovered in Stage 0 (`environment.yaml`—never assumed; missing network facts block compose). In `hardened: true`, spans **3 AZs** in private subnets.
- **Egress routing (`network.egress`)**: `nat` (refused when `hardened: true`), `network_firewall` (allow-listed to IdP JWKS, Cognito, SAP host if activated, approved APIs), or `customer_inspection_vpc`.
- **VPC Endpoints**: Deployed **only for activated services** (Bedrock Runtime, Bedrock Agent Runtime, AgentCore, S3 Gateway, KMS, Secrets Manager, STS, Step Functions, Textract, CloudWatch Logs, ECR). Reuses shared VPC endpoints when present.
- **Hardened guardrails**: VPC Flow Logs enabled; account SCP blocks new NAT Gateways or Internet Gateways.

### 4.2 `Auth` — Identity, Federation & Machine Access
- **Modes (`auth.mode`)**: `cognito_native` (default), `cognito_federated` (OIDC/SAML to Entra ID/Okta; local users off when hardened), `oidc_direct_api` (direct Entra PKCE, no Cognito), and `m2m` (Cognito client credentials or IAM SigV4 in `strict`).
- **RBAC & Multi-Tenant Claims**: Missing `roles`/`groups` claim = **deny by default**. In `pooled` and `multi_company`, `onech.aiapps.tenancy.resolve()` maps Entra groups to `tenant_id`, with Microsoft Graph lookup on JWT group overage. MFA required in `strict`.

### 4.3 `Site` — Back-Office Web Application
- **Build & Hosting**: Compiled in CI (Vite + React + `@onech/aiapps-ui` Cloudscape composites, or BYO UI; WCAG 2.2 AA contrast `>= 4.5:1` gate), hosted in private KMS-encrypted S3 behind **CloudFront OAC** + AWS WAF.

### 4.4 `ChatEdge` — Public Website Chatbot Edge
- **Hosting**: S3 + CloudFront serving `@onech/aiapps-chat-widget` (`< 150 KB` gzipped), themed from `customer.json`.
- **Edge Security**: WAF origin lock (`allowedOrigins`), IP rate limit (`sessionsPerIpPerHour`), Bot Control + CAPTCHA. `POST /session` Lambda mints a 15-minute Cognito M2M JWT (`chat/invoke` scope, zero user PII) + `threadId`.

### 4.5 `Api` — REST API & Application Compute
- **Gateway & Compute**: API Gateway (Public + WAF, or **Private API Gateway** when `hardened: true`) backed by VPC Lambdas (`python3.14` with SnapStart, p95 init `<= 1 s`; `nodejs24.x` for TS handlers) running `onech.aiapps.api` (Powertools REST resolver, RBAC, pagination, CSV/Excel export, RFC 7807 errors).

### 4.6 `Database` — PostgreSQL, Schemas & Tenant Isolation
- **Engine by Profile**: `standard` = Aurora PG Serverless v2 (`0.5–4` ACU; `0` ACU auto-pause in `dev` only); `budget` = RDS `t4g.small` Single-AZ; `strict`/`hardened` = Aurora PG Serverless v2 + Multi-AZ reader (RDS Proxy only above ~100 connections after measuring `SET LOCAL` pinning).
- **Isolation & Safety**: Deterministic names + `RemovalPolicy.RETAIN` (exit `15` on destructive replace without `--allow-replace`). Separate `migrator` role vs `app` role (`NOBYPASSRLS`, owns no tables). Every SDK table carries `tenant_id` with **`FORCE ROW LEVEL SECURITY`** in `pooled` and `multi_company`, enforced via `SET LOCAL` inside `db.tenant_scope()` (denies `NULL` tenant).

### 4.7 `IngestBucket` — Document Storage & Event Triggers
- **Buckets**: Deterministic S3 buckets (`ingest/`, `landing/`, `curated/`, `export/`), KMS CMK per data domain when hardened. Per-tenant S3 prefix + mandatory KMS encryption context in `pooled`/`multi_company`. S3 Event Notifications (`@on_s3_event`) trigger `Workflow` or `DataPipeline`.

### 4.8 `Guardrail` & LLM Inference Layer (`onech.aiapps.llm`)
- **Invocation**: Amazon Bedrock `Converse`/`ConverseStream` via VPC Endpoint; versioned prompts in **Bedrock Prompt Management**.
- **Runtime Residency**: Enforced on **every runtime call** (`standard`: Claude global exception + Nova APAC; `budget`: Nova APAC or opt-in in-region Kimi K2.5; `strict`/`hardened`: in-region `anthropic.claude-sonnet-5` only, Nova Pro judge & Standard Guardrails only if `policy.yaml#geo_allowed` lists them).
- **Guardrails & SEA PII**: Bedrock Guardrails (`classic` in-region vs `standard` `apac.guardrail.v1:0`) plus in-compute **custom PII recogniser** (Presidio + SEA regex pattern pack for NRIC/FIN, MyKad, PhilSys, PH TIN, NIK + LLM verification) for TH/MS/ID/TL and voice.
- **Quotas**: Server-side per-task & per-tenant quota enforcement backed by account-level AWS Budgets hard-stop actions.

### 4.9 `Workflow` — Document AI, Voice, HITL & Batch Processing
- **Orchestration**: **AWS Step Functions** built on **AWS GenAI IDP Accelerator (`cdklabs.genai-idp`)** in Phase 1.
- **Engines**: Preprocessing Lambda (`pypdfium2`) → **Amazon Textract** (EN & supported languages) or Bedrock **`vision_llm`** (TH/VI/MS/ID/TL, handwriting, non-English). `[voice]` extra uses **Amazon Transcribe** + custom PII recogniser.
- **HITL & Batch**: Step Functions `waitForTaskToken` pauses for Cloudscape review (`proposer != approver`, quorum). Long runs (`reconcile`) execute on **ECS Fargate** or **AWS Batch**.

### 4.10 `ErpConnector` — SAP & External Business Targets
- **Connectivity**: Deployed only when `sap` is activated. Routes via allow-listed VPC egress to `s4_odata`, `ecc_btp_proxy`, or `b1` (ODP-RFC excluded). Credentials via **Secrets Manager ARN** only. Writes (`prefill`/`post`) execute strictly from approved HITL records, idempotent on `document_id`.

### 4.11 `Agent` — Strands Agents on Bedrock AgentCore Runtime
- **Compute**: **Amazon Bedrock AgentCore Runtime** (FAST) serving AG-UI SSE at `/invocations`, VPC mode when `hardened: true`, custom JWT authorizer, and **AgentCore Memory** (24h TTL).
- **Agent Authority (checked at `cdk synth`)**: Every tool declares `read` | `write` | `outbound`; untrusted-content agents hold zero tools; no untrusted-to-outbound path without HITL; tools act with the calling principal's permissions (e.g., RO DB role + RLS).

### 4.12 `Knowledge` — Bedrock Knowledge Base & S3 Vectors
- **Vector Store & Embed**: **Amazon S3 Vectors** (in-region, p95 `<= 150 ms` warm) + `cohere.embed-multilingual-v3` (immutable per KB). S3 (with `*.metadata.json` ACL/tenant/lang sidecars) and Web Crawler data sources only; EventBridge scheduled `StartIngestionJob`.

### 4.13 `DataPipeline` — Landing-Zone-Inward Ingestion & Erasure
- **Boundary**: Upstream extraction stays outside SDK (Customer ETL → DMS Serverless / AppFlow / Glue zero-ETL SAP OData V2 → optional `dlt`).
- **Pipeline**: S3 `landing/` + manifest → parse, normalise, dedupe, PII-redact (Comprehend EN + Presidio SEA pack), quality, chunk → Postgres (`raw_`, `stg_`, `core_`), S3 `curated/`, Bedrock KB + `manifests/{run_id}.json`.
- **Erasure (`delete_subject`)**: Cascading delete across S3, S3 Vectors, Postgres, plus **KMS crypto-shredding** for Object Lock log/audit buckets.

### 4.14 `OntologyStore` — Semantic Layer (Phase 3)
- **Compile & Runtime**: `onech aiapps ontology compile` generates `ontology.lock.json`, Postgres RLS & view migrations, KB filters, `ontology.osi.yaml`, and golden-query evals (CI fails closed on `information_schema` drift). Stored in Postgres `onech_ontology.*` with `pgvector` (or dbt/Cube adapters; Neptune Analytics opt-in only).

### 4.15 `Feedback` — Human Feedback, Sampling & Evaluation Loop
- **Ingestion & Sampling**: Rate-limited Feedback Lambda redacts comments (off by default for regulated tenants), writes `feedback_event` & `trace_snapshot` to Postgres, emits OTel `gen_ai.evaluation.result`. EventBridge + Step Functions stratified sampler feeds SME review queue.
- **Evals**: **AgentCore Evaluations** (custom evaluators only for `strict`/`hardened`) + optional **Bedrock Advanced Prompt Optimization**. Adjudicated Tier 2/3 labels promote to golden sets only via CODEOWNERS PR.

### 4.16 `Observability` — Logging, Audit, Cost & Compliance Evidence
- **Telemetry**: PII-redacted CMK CloudWatch Logs, EMF KPI dashboards, OTel traces (`prompt content capture = OFF`).
- **Hardened Audit**: CloudTrail data events + integrity validation; Bedrock invocation logs replicated as ciphertext (per-subject/domain KMS keys) to an **S3 Object Lock** bucket in Log Archive account; Firehose → SIEM; signed release manifest in Object Lock S3.

### 4.17 `ControlPlane` — Pooled Control Plane (Default) & BYOA
Deployed **by default** (`aiapps.tenancy.mode: pooled`), with `multi_company` and dedicated `single` available as opt-in isolation modes:
- **Control Plane Account (1CloudHub-owned, Pooled Default)**: Hosts the global tenant registry, audited tenant onboarding workflows, Entra/IdP tenant routing, cross-tenant metering & billing aggregation, and server-side quota management.
- **Pooled Data Plane Account(s) (1CloudHub-owned)**: Runs shared `Api`, `Workflow`, `Agent`, `Database` (`FORCE RLS`), `IngestBucket` (per-tenant prefix + KMS context), and `Knowledge` (tenant ACL filter), enforcing residency and KMS rules per tenant.
- **BYOA Option (`byoa: true`)**: Deploys a tenant's Data Plane stack inside the **customer's own AWS account**, linked to 1CloudHub's pooled Control Plane via scoped cross-account IAM/API boundaries.

---

## 5. CI/CD & Staged Deployment Pipeline Architecture

Deployments never run from a laptop (`deploy` exits `12` outside CI OIDC / CodeBuild, except in accounts tagged `sandbox`).

| Pipeline Stage | Execution Environment | Key Deployment Controls |
| --- | --- | --- |
| **PR Gate (L0–L5)** | GitHub Actions or CodeBuild (**no AWS creds, no Bedrock calls**, `< 15 min`) | `ruff`, `pyright`, `pytest` (`moto` + recorded Converse fixtures + `testcontainers` PG), `cdk synth` + `cdk-nag` + `cfn-guard` + `checkov`, `gitleaks`, licence & SBOM scan, orphan resource check, agent-authority check. Protected paths locked via `CODEOWNERS`. |
| **Preflight (Step 0)** | CI assuming JIT deploy role | 10 read-only checks + **ephemeral VPC probe Lambda** verifying private-subnet DNS/TLS to SAP/IdP/CodeArtifact/Bedrock, then torn down. |
| **Staging Deploy** | Target Data Plane (`staging`) | Automated deploy under strict diff policy (zero IAM, network, or data-store deletions); ZAP API scan, authz suite, tenant isolation suite, and customer-data evals. |
| **Production Deploy** | Target Data Plane (`prod`) | Saved, content-hashed CloudFormation changeset; `change_control: required` enforces `--change-ref` (exit `13`) and `approver != author`. Applied via JIT IAM role with permission boundaries. Emits `outputs.json` + signed release manifest. |

---

## 6. Deployment Matrix by Profile & Phase

### 6.1 Profile & Hardening Overlay Comparison

| Dimension | `budget` | `standard` (Default) | `strict` | `strict` + `hardened: true` |
| --- | --- | --- | --- | --- |
| **Database** | RDS `t4g.small` Single-AZ | Aurora PG Serverless v2 (`0.5–4` ACU) | Aurora PG Serverless v2 + Multi-AZ reader | Aurora PG Serverless v2 + Multi-AZ reader; Proxy if `>100` conns |
| **Network & Egress** | Private subnets + NAT | Private subnets + NAT | Private subnets + NAT or Firewall | 3 AZ private subnets; **NAT refused** (`network_firewall` / `customer_inspection_vpc`); VPC endpoints; Private API GW; AgentCore VPC mode; SCP blocking NAT/IGW |
| **Models & Residency** | Nova Lite/Pro (`apac.` geo); opt-in Kimi K2.5 | Claude (`global.*` exception) + Nova (`apac.` geo) | In-region Claude Sonnet 5; Nova Pro judge & Std Guardrails only if `geo_allowed` | Same as `strict` + account policy denying cross-region inference + alarm + custom evaluators only |
| **Auth** | `cognito_native` | Native / Federated / Entra direct | Federated or Entra direct; MFA required | Same as `strict`; local Cognito users **off**; JIT support via Identity Center; quarterly break-glass |
| **Encryption & Audit** | AWS-managed / single KMS | KMS + 90d redacted logs | KMS CMK + 90d redacted logs | **Per-domain customer CMKs**; CloudTrail data events; Bedrock logs to Object Lock Log Archive; Firehose SIEM; crypto-shredding |
| **Extra Overhead** | Baseline | Baseline | Multi-AZ DB overhead | `+US$450–1,200/mo` |

### 6.2 Phased Rollout

| Phase | Deployed Components | Upstream AWS Foundations |
| --- | --- | --- |
| **Phase 1: Lean Core** | `onech-aiapps` (Py runtime + CLI), Python CDK `Solution` (`ControlPlane` pooled default, `Network`, `Auth`, `Api`, `Database` with `FORCE RLS`, `IngestBucket`, `Workflow`, `ErpConnector`, `Guardrail`, `Observability`), `doc-ai-erp` recipe, `pooled` default (+ `single` opt-in), `budget`/`standard`/`strict` profiles, CodeArtifact, nightly sandbox accounts. | **AWS GenAI IDP Accelerator (`v0.6.15` / `cdklabs.genai-idp 0.3.1`)** and **FAST (`v0.4.2`)**. |
| **Phase 2: Widen** | `Agent` (AgentCore Runtime + Memory), `Knowledge` (Bedrock KB + S3 Vectors), `ChatEdge` + widget, `Feedback` + AgentCore Evaluations + `experiments` loop, `DataPipeline` + `dlt`, `[voice]`, `kpi`, runtime DB config, `multi_company` tenancy, `website-chatbot`, `data-chat`, `rag-helpdesk`, AWS Marketplace listing. | **Bedrock AgentCore**, **S3 Vectors**, **AgentCore Evaluations**, **DMS / AppFlow / Glue zero-ETL**. |
| **Phase 3: Platform** | `jsii` TS CDK (`@onech/aiapps-cdk`), `@onech/aiapps` TS runtime, `@onech/aiapps-ui` (`Site`), `OntologyStore` (`pgvector`), BYOA Data Plane linking, `hardened: true` overlay + regulatory evidence pack, SDK feedback triage pipeline, `reconcile` (Fargate/Batch), `kyc`, `sap-agent`. | **AWS Network Firewall**, **S3 Object Lock**, **ECS Fargate / AWS Batch**, **Bedrock Advanced Prompt Optimization**. |
