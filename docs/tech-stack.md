# Tech Stack & Architecture Decisions (ARM64-First AWS)

Locked via Green Team vs. Red Team review on **29 Nov 2026**. All runtimes, AWS images, and package versions are verified and pinned in [versions.md](versions.md), [pyproject.toml](../pyproject.toml), and [package.json](../package.json).

---

## 1. Core Baseline Stack

- **Compute & API (ARM64 Everywhere):**
  - **Fast CRUD (<10s):** API Gateway HTTP API (native Cognito JWT authorizer) -> **AWS Lambda (`ARM_64`, `python3.14` AL2023)** with `aws-lambda-powertools==3.41.0`, `pydantic==2.14.4`, `pydantic-settings==2.16.3`.
  - **Streaming LLM Chat (SSE <=15m, \$0 idle):** **CloudFront (OAC) -> Lambda Function URL (`RESPONSE_STREAM`, `ARM_64`, outside VPC)** validating Cognito JWTs in-handler.
  - **Async Extraction / Batch:** `202 Accepted` -> **SQS / Step Functions** -> Lambda `ARM_64`.
- **AI / LLM:**
  - **Amazon Bedrock** in-region (`ap-southeast-1`, `data_residency: region_only`, rejecting `global.*` and `apac.*` at runtime unless `geo_allowed` is explicitly enabled).
  - Direct **`boto3==1.44.9`** Bedrock Converse API + `pydantic==2.14.4` structured outputs.
  - Default model: **Claude Sonnet 5** (in-region) + **Bedrock Guardrails Classic tier** (in-region).
  - Observability: **`aws-lambda-powertools==3.41.0`** (Logger + EMF Metrics + X-Ray Tracer).
- **Data & Storage (PostgreSQL + `pgvector` + SQL/PGQ-Ready Graph):**
  - **Amazon RDS for PostgreSQL `18.3-R2`** on Graviton (`db.t4g.micro` dev with 0 NAT Gateways; `db.t4g.small` Multi-AZ + 1 NAT Gateway in small prod), **`pgvector` 0.8.1+** (includes CVE-2026-3172 fix), **`ltree`**, `psycopg[binary]==3.3.9`, `alembic==1.20.1`, `testcontainers==4.15.0`.
  - **Graph Data Pattern (Verified 29 Nov 2026):**
    - No released PostgreSQL version supports native SQL/PGQ (`CREATE PROPERTY GRAPH` / `GRAPH_TABLE`) yet—SQL/PGQ was reverted in PostgreSQL 19 Beta 4 (24 Sep 2026) and deferred past PG 19.0.
    - PostgreSQL 19.0 on Amazon RDS is Preview Environment only (23 Nov 2026); `18.3-R2` is the latest production GA version.
    - Apache AGE (`age`) is not supported on Amazon RDS or Aurora PostgreSQL (`apache/age#998`).
    - Therefore, model graph data as relational **`graph_nodes` + `graph_edges`** tables queried with **`WITH RECURSIVE` CTEs** (`SEARCH DEPTH FIRST` + `CYCLE` detection) joined directly with **`pgvector`** HNSW indexes (see [0001_init_pgvector_and_graph.py](../migrations/versions/0001_init_pgvector_and_graph.py)). This maps 1-to-1 onto SQL/PGQ once PostgreSQL ships it.
  - **Amazon S3** (presigned uploads + lifecycle rules) for documents and exports.
- **Frontend & Auth:**
  - **Static SPA on S3 + CloudFront (OAC):** **React `19.3.1`**, **TypeScript `6.0.3`**, **Vite `8.3.8`**, **Tailwind CSS v4** (`tailwindcss==4.3.5`, `@tailwindcss/vite==4.3.5`), **`shadcn/ui` + Radix UI** (`radix-ui==1.8.1`), **`lucide-react==1.84.0`**, **`zod==4.6.7`**, managed with **`pnpm@12.23.0`** on **Node.js `26.13.1` Active LTS** (Lambda `nodejs26.x` GA 20 Nov 2026, supported to 2029; `24.22.3` fallback if `jsii==6.0.25` hits an edge case).
  - **Amazon Cognito User Pools** (<10,000 MAUs free) + **`aws-amplify==6.22.2`** isolated inside `frontend/src/lib/auth.ts`.
- **IaC, CI/CD & Quality Gates:**
  - **AWS CDK (Python):** `aws-cdk-lib==2.278.0`, `constructs==10.8.1`, `cdk-nag==3.1.0` (audited Dev vs. Prod suppression profile), CLI `aws-cdk==2.1149.0`.
  - **GitHub -> AWS CodeConnections -> Existing CodePipeline V2 -> CodeBuild ARM64:**
    - PR checks: `ARM_LAMBDA_CONTAINER` (`BUILD_LAMBDA_4GB`) via CodeBuild GitHub webhook—fast startup, zero Docker-in-Docker (native `uv` ARM64 packaging before `cdk synth`).
    - Deploys (`main` -> Dev -> Prod): `ARM_CONTAINER` (`BUILD_GENERAL1_SMALL`, 4 GiB RAM / 2 vCPU, ~\$0.0034/min).
    - Pre-baked slim ARM64 ECR image ([ci/Dockerfile.codebuild-arm64](../ci/Dockerfile.codebuild-arm64)) + S3 cache.
  - **QA / Security:** `uv==0.13.9`, `ruff==0.17.6`, `pyright==1.1.414`, `pytest==9.2.0`, `moto==5.2.5`, `syrupy==7.0.3`, `@biomejs/biome==2.6.8`, `vitest==5.1.1`, `cfn-lint==1.61.0`, `gitleaks` (`v8.30.1`).

---

## 2. Optional Escape Hatches (Opt-In Only)

| Trigger | Escape Hatch | Verified Pins |
| --- | --- | --- |
| **Deep Multi-Hop Graph / openCypher** | Self-hosted PG 18 ARM64 + Apache AGE `1.7.0` on Graviton EC2 (low cost, higher ops) OR **Amazon Neptune** (only once evals prove >4-hop SQL CTEs bottleneck). | Apache AGE `1.7.0` (PG 18) |
| **Heavy Native Libs (>250 MB Zip)** | **ARM64 Container-Image Lambda** (10 GB limit) built on `ARM_CONTAINER`. | AL2023 Python `3.14` ARM64 base |
| **Multi-Step Agent Tool Loops** | **Strands Agents** (+ OTel spans if needed). | `strands-agents==1.65.0`, `strands-agents-tools==0.9.0`, `bedrock-agentcore==1.27.0`, `opentelemetry-sdk==1.45.2` |
| **Offline Eval Judge (CI Only)** | Gated by explicit `geo_allowed: [judge]`. | `apac.amazon.nova-pro-v1:0` |
| **>15m WebSockets / High Sustained RPS** | **ECS Fargate ARM64 (`linux/arm64`)** behind ALB. | `fastapi==0.165.0`, `uvicorn==0.54.0` |

---

## 3. Honest Monthly AWS Cost Profile (Excl. Bedrock Token Usage)

| Component | Dev (RDS `db.t4g.micro`, 0 NAT GW) | Small Prod (RDS `db.t4g.small`, 1 NAT GW) |
| --- | --- | --- |
| **Compute (Lambda ARM64 + HTTP API + Fn URL SSE)** | ~\$0–\$2 | ~\$5–\$20 |
| **Frontend (S3 + CloudFront OAC)** | ~\$1 | ~\$2–\$5 |
| **Auth (Cognito <10k MAU)** | \$0 | \$0 |
| **Database (RDS PostgreSQL `18.3-R2` Graviton)** | ~\$6–\$15 *(auto-stop nights/wknds)* | ~\$26–\$30 *(+~\$22/mo if RDS Proxy)* |
| **Networking (VPC Tax)** | \$0 *(isolated private subnets; streaming Lambda outside VPC)* | ~\$45–\$80 *(1x NAT GW + data / VPC endpoints)* |
| **CI/CD (CodeBuild ARM64 + CodePipeline V2 + ECR/S3)** | ~\$2–\$5 | ~\$5–\$10 |
| **Logs / Metrics (CloudWatch + S3)** | ~\$2–\$5 | ~\$10–\$25 *(+WAFv2 ~\$10+/mo if mandated)* |
| **Estimated Monthly Total** | **~\$11–\$28 / mo** | **~\$93–\$170 / mo** |
