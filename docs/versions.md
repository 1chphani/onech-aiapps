# Locked versions

Versions were checked against PyPI, npm, GitHub releases and the AWS Lambda runtime list on 22 Nov 2026. Every dependency is pinned exactly; `pyproject.toml` and `package.json` in the repo root carry the same pins. Upgrades are deliberate PRs, never ranges.

## Runtimes

| Runtime | Pin | Note |
| --- | --- | --- |
| Python | 3.14.10 | Lambda `python3.14`. 3.15 is preview on Lambda, so not used |
| Node.js | 26.13.1 Active LTS | Lambda `nodejs26.x` (GA 20 Nov 2026, to 2029; `24.22.3` fallback if `jsii` hits an edge case) |
| TypeScript | 6.0.3 | jsii 6.0.25 needs TypeScript ~6.0; TypeScript 7.0.2 is not compatible |

## Python: runtime (`onech.aiapps`)

**Core dependencies** (thin Lambda runtime; stays under 250 MB / 1 s cold-start limits):

| Package | Version |
| --- | --- |
| boto3 | 1.44.9 |
| aws-lambda-powertools | 3.41.0 |
| pydantic | 2.14.4 |
| pydantic-settings | 2.16.3 |
| jsonschema | 4.26.0 |
| opentelemetry-sdk | 1.45.2 |
| PyYAML | 6.0.4 |
| PyJWT | 2.15.1 |
| cryptography | 50.0.2 |

**Phase 1 optional extras** (installed only when activated in `onech.yaml`; verified by orphan gate):

| Extra | Package | Version |
| --- | --- | --- |
| `[db]` | psycopg (dynamic-linked / pure-Python, not `[binary]`) | 3.3.9 |
| `[db]` | alembic | 1.20.1 |
| `[docai]` | pypdfium2 | 5.15.2 |
| `[excel]` | xlsxwriter | 3.3.3 |
| `[excel]` | openpyxl | 3.1.5 |
| `[sap]` | pyodata | 1.12.2 |
| `[sap]` | httpx | 0.28.1 |
| `[pii]` | presidio-analyzer | 2.2.366 |
| `[pii]` | presidio-anonymizer | 2.2.366 |

**Phase 2 optional extras**: `[agents]` (`strands-agents` 1.65.0, `strands-agents-tools` 0.9.0, `bedrock-agentcore` 1.27.0, `ag-ui-protocol` 1.0.0, `sqlglot` 30.33.0); `[connectors]` (`dlt` 1.32.0, `delta-sharing` 1.5.0, `databricks-sql-connector` 4.10.0).

## Python: CDK, CLI and tooling

| Package | Version |
| --- | --- |
| aws-cdk-lib | 2.278.0 |
| constructs | 10.8.1 |
| cdk-nag | 2.38.2 |
| cdklabs.genai-idp (IDP Accelerator constructs) | 0.3.1 |
| typer | 0.29.2 |
| rich | 15.0.0 |
| copier | 9.19.1 |
| libcst | 1.9.0 |
| uv | 0.13.9 |
| hatchling | 1.33.0 |
| bedrock-agentcore-starter-toolkit | 0.3.14 |

## Python: testing, quality and security

| Package | Version |
| --- | --- |
| pytest | 9.2.0 |
| pytest-cov | 7.1.0 |
| pytest-xdist | 3.8.0 |
| pytest-copie | 0.3.1 |
| hypothesis | 6.170.17 |
| moto | 5.2.5 |
| syrupy | 7.0.3 |
| schemathesis | 4.33.4 |
| testcontainers | 4.15.0 |
| locust | 2.47.0 |
| strands-agents-evals | 1.11.0 |
| deepeval | 4.3.4 |
| ragas | 0.4.4 |
| inspect-ai | 0.3.291 |
| scikit-learn | 1.9.1 |
| garak | 0.17.1 |
| pyrit | 1.2.1 |
| ruff | 0.17.6 |
| pyright | 1.1.414 |
| sqlfluff | 4.5.0 |
| cfn-lint | 1.61.0 |
| checkov | 3.4.6 |
| bandit | 1.9.4 |
| pip-audit | 2.10.1 |
| mutmut | 3.9.0 |
| detect-secrets | 1.5.0 |
| cyclonedx-bom | 9.0.0 |
| pip-licenses | 5.5.5 |

## npm (Phase 1 static `onech Blueprint`, Phase 2 chat UIs, Phase 3 TypeScript packages)

| Package | Version |
| --- | --- |
| pnpm (`packageManager`) | 12.23.0 |
| aws-cdk-lib | 2.278.0 |
| aws-cdk (CLI) | 2.1149.0 |
| constructs | 10.8.1 |
| cdk-nag | 2.38.2 |
| @cdklabs/genai-idp | 0.3.1 |
| jsii | 6.0.25 |
| jsii-rosetta | 6.0.25 |
| jsii-pacmak | 1.143.0 |
| projen | 0.105.7 |
| typescript | 6.0.3 |
| @aws-sdk/client-bedrock-runtime | 3.1175.0 |
| @aws-sdk/client-s3 | 3.1175.0 |
| aws-amplify | 6.22.2 |
| ai (Vercel AI SDK) | 7.0.184 |
| @ai-sdk/react | 4.0.189 |
| radix-ui (shadcn/ui primitives) | 1.8.1 |
| tailwindcss | 4.3.5 |
| @tailwindcss/vite | 4.3.5 |
| lucide-react | 1.84.0 |
| @tanstack/react-query | 5.108.4 |
| class-variance-authority | 0.7.1 |
| clsx | 2.1.1 |
| tailwind-merge | 3.7.1 |
| @ag-ui/client | 1.0.5 |
| react / react-dom | 19.3.1 |
| vite | 8.3.8 |
| zod | 4.6.7 |
| ajv | 8.20.0 |
| json-schema-to-typescript | 16.0.0 |
| vitest | 5.1.1 |
| @playwright/test | 1.65.1 |
| @axe-core/playwright | 4.14.0 |
| promptfoo | 0.126.0 |
| eslint | 10.15.0 |
| prettier | 3.10.1 |
| @biomejs/biome | 2.6.8 |
| release-please | 17.11.2 |
| @cyclonedx/cyclonedx-npm | 7.0.1 |
| license-checker-rseidelsohn | 5.0.1 |

## Database & CI/CD (ARM64, checked 29 Nov 2026)

| Component | Pin | Note |
| --- | --- | --- |
| Amazon RDS PostgreSQL | `18.3-R2` (Graviton `db.t4g.*`) | Latest production GA on RDS; includes `pgvector` 0.8.1+ (CVE-2026-3172 fix) and `ltree`. Native SQL/PGQ was reverted from PG 19 Beta 4 (24 Sep 2026) and PG 19.0 is RDS Preview-only; graph data uses SQL/PGQ-ready `graph_nodes`/`graph_edges` + `WITH RECURSIVE` CTEs |
| AWS CodeBuild ARM64 image | `aws/codebuild/amazonlinux-aarch64-standard:4.0` | AL2023 ARM64 base for pre-baked ECR build image (`ARM_LAMBDA_CONTAINER` for PR checks, `ARM_CONTAINER` `BUILD_GENERAL1_SMALL` for deploys) |

## Binaries and upstream templates

| Tool | Version |
| --- | --- |
| cfn-guard | 3.3.0 |
| gitleaks | v8.30.1 |
| k6 | v2.4.0 |
| trivy (signature-verified) | v0.76.2 |
| osv-scanner | v2.7.1 |
| cosign | v3.1.6 |
| GenAI IDP Accelerator | v0.6.15 |
| FAST (Fullstack AgentCore Solution Template — Phase 2) | v0.4.2 |

## Pending pins (verify & lock before Phase 2/3 CI)

Phase 1 security/test tools (`pytest-copie`, `bandit`, `pip-audit`, `osv-scanner`, `trivy`, `cosign`, `mutmut`, `scikit-learn`, `pnpm`) are now locked above. Remaining deferred pins:

- **Phase 2/3**: `semgrep` / `opengrep`, `prowler`.

## Models (Bedrock, by profile)

| Use | Model id | Where |
| --- | --- | --- |
| Strict generation | `anthropic.claude-sonnet-5` | in-region ap-southeast-1 (confirm via Gate 0 `ListInferenceProfiles`) |
| Strict judge (if `geo_allowed: [judge]`) | `apac.amazon.nova-pro-v1:0` | APAC geo |
| Strict Guardrails (if `geo_allowed: [guardrails]`) | `apac.guardrail.v1:0` (Standard tier) | APAC geo; otherwise Classic tier in-region |
| Budget / extraction (geo) | `apac.amazon.nova-pro-v1:0`, `apac.amazon.nova-lite-v1:0` | APAC geo (`inference: geo`; not allowed under strict `region_only` without `geo_allowed`) |
| Standard / fast chat (global) | Claude Haiku 5.5 | global only; rejected under `data_residency: region_only` |
| Optional open-weight | `moonshotai.kimi-k2.5` | in-region; Chinese-origin rule in the spec applies |

`global.*` inference is rejected under `data_residency: region_only` and is off by default for BFSI.
