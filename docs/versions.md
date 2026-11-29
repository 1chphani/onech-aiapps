# Locked versions

Versions were checked against PyPI, npm, GitHub releases and the AWS Lambda runtime list on 22 Nov 2026. Every dependency is pinned exactly; `pyproject.toml` and `package.json` in the repo root carry the same pins. Upgrades are deliberate PRs, never ranges.

## Runtimes

| Runtime | Pin | Note |
| --- | --- | --- |
| Python | 3.14.10 | Lambda `python3.14`. 3.15 is preview on Lambda, so not used |
| Node.js | 24.22.3 LTS | Lambda `nodejs24.x`. Node 26 is preview on Lambda |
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

**Phase 1 optional extras** (installed only when activated in `onech.yaml`; verified by orphan gate):

| Extra | Package | Version |
| --- | --- | --- |
| `[db]` | psycopg (dynamic-linked / pure-Python, not `[binary]`) | 3.3.9 |
| `[docai]` | pypdfium2 | 5.15.2 |
| `[excel]` | xlsxwriter | 3.3.3 |
| `[excel]` | openpyxl | 3.1.5 |
| `[sap]` | pyodata | 1.12.2 |
| `[sap]` | httpx | 0.28.1 |
| `[pii]` | presidio-analyzer | 2.2.366 |
| `[pii]` | presidio-anonymizer | 2.2.366 |

**Phase 2 optional extras**: `[agents]` (`strands-agents` 1.65.0, `strands-agents-tools` 0.9.0, `bedrock-agentcore` 1.27.0, `ag-ui-protocol` 1.0.0, `sqlglot` 30.33.0); `[connectors]` (`dlt` 1.32.0).

## Python: CDK, CLI and tooling

| Package | Version |
| --- | --- |
| aws-cdk-lib | 2.278.0 |
| constructs | 10.8.1 |
| cdk-nag | 3.1.0 |
| cdklabs.genai-idp (IDP Accelerator constructs) | 0.3.1 |
| typer | 0.29.2 |
| rich | 15.0.0 |
| copier | 9.19.1 |
| libcst | 1.9.0 |
| uv | 0.13.9 |
| bedrock-agentcore-starter-toolkit | 0.3.14 |

## Python: testing, quality and security

| Package | Version |
| --- | --- |
| pytest | 9.2.0 |
| pytest-cov | 7.1.0 |
| pytest-xdist | 3.8.0 |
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
| garak | 0.17.1 |
| pyrit | 1.2.1 |
| ruff | 0.17.6 |
| pyright | 1.1.414 |
| sqlfluff | 4.5.0 |
| cfn-lint | 1.61.0 |
| checkov | 3.4.6 |
| detect-secrets | 1.5.0 |
| cyclonedx-bom | 9.0.0 |
| pip-licenses | 5.5.5 |

## npm (Phase 2 chat UIs, Phase 3 TypeScript packages)

| Package | Version |
| --- | --- |
| aws-cdk-lib | 2.278.0 |
| aws-cdk (CLI) | 2.1149.0 |
| constructs | 10.8.1 |
| cdk-nag | 3.1.0 |
| @cdklabs/genai-idp | 0.3.1 |
| jsii | 6.0.25 |
| jsii-rosetta | 6.0.25 |
| jsii-pacmak | 1.143.0 |
| projen | 0.105.7 |
| typescript | 6.0.3 |
| @aws-sdk/client-bedrock-runtime | 3.1175.0 |
| @aws-sdk/client-s3 | 3.1175.0 |
| aws-amplify | 6.22.2 |
| @cloudscape-design/components | 3.0.1421 |
| @cloudscape-design/global-styles | 1.0.72 |
| deep-chat | 2.5.1 |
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

## Binaries and upstream templates

| Tool | Version |
| --- | --- |
| cfn-guard | 3.3.0 |
| gitleaks | v8.30.1 |
| k6 | v2.4.0 |
| GenAI IDP Accelerator | v0.6.15 |
| FAST (Fullstack AgentCore Solution Template) | v0.4.2 |

## Pending pins (verify & lock before Phase 1 CI)

Required by [spec.md](spec.md) and [test-plan.md](test-plan.md) but not yet locked on 22 Nov 2026; pin exact versions (and verify signatures/digests for binaries) before W1 CI goes live:

- **Phase 1**: `pytest-copie` (L5b recipe tests), `bandit`, `pip-audit`, `osv-scanner`, `trivy` (binary digest + cosign signature verification per post-March-2026 rule).
- **Phase 2/3**: `semgrep` / `opengrep`, `prowler`, `mutmut`, `scikit-learn` (for `cohen_kappa_score`), `pnpm` (`packageManager` pin in `package.json`).

## Models (Bedrock, by profile)

| Use | Model id | Where |
| --- | --- | --- |
| Strict generation | `anthropic.claude-sonnet-5` | in-region ap-southeast-1 |
| Strict judge (if `geo_allowed: [judge]`) | `apac.amazon.nova-pro-v1:0` | APAC geo |
| Strict Guardrails (if `geo_allowed: [guardrails]`) | `apac.guardrail.v1:0` (Standard tier) | APAC geo; otherwise Classic tier in-region |
| Budget / extraction (geo) | `apac.amazon.nova-pro-v1:0`, `apac.amazon.nova-lite-v1:0` | APAC geo (`inference: geo`; not allowed under strict `region_only` without `geo_allowed`) |
| Standard / fast chat (global) | Claude Haiku 5.5 | global only; rejected under `data_residency: region_only` |
| Optional open-weight | `moonshotai.kimi-k2.5` | in-region; Chinese-origin rule in the spec applies |

`global.*` inference is rejected under `data_residency: region_only` and is off by default for BFSI.
