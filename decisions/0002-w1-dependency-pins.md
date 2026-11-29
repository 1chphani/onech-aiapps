# Decision 0002: Phase 1 Week 1 Runtime & Build Dependency Pins

- **Status:** applied
- **Date:** 2026-11-29
- **Owner:** @1chphani

## Context

Phase 1 Week 1 (`F0-MONOREPO`, `F1-CONTRACTS`, `F3-CONFIG`, `M2-AUTH`) requires:
1. A PEP 517 build backend for the split `uv` workspace packages (`packages/aiapps` and `packages/aiapps-cli`).
2. Safe YAML parsing (`yaml.safe_load`) for `onech.yaml`, `requirements.yaml`, `environment.yaml`, `policy.yaml`, and `gaps.yaml`.
3. In-Lambda RS256/ES256 JWKS JWT verification for `onech.aiapps.auth` across `cognito_native`, `cognito_federated`, `oidc_direct_api`, and `m2m`.

Per `AGENTS.md` §2 and `docs/versions.md`, all Python dependencies must use exact pins verified against PyPI and comply with the approved licence list in `licences.csv`.

## Decision

Add the following exact pins to `packages/aiapps/pyproject.toml`, `packages/aiapps-cli/pyproject.toml`, `docs/versions.md`, and `uv.lock`:

| Package | Exact Pin | Licence | Purpose |
| --- | --- | --- | --- |
| `hatchling` | `1.33.0` | MIT | PEP 517 build backend for `onech-aiapps` and `onech-aiapps-cli` |
| `PyYAML` | `6.0.4` | MIT | `yaml.safe_load` / deterministic YAML serialization for config & CLI |
| `PyJWT` | `2.15.1` | MIT | JWT verification (`RS256`/`ES256`, JWKS) in `onech.aiapps.auth` |
| `cryptography` | `50.0.2` | Apache-2.0 OR BSD-3-Clause | Cryptographic backend for `PyJWT` RSA/ECDSA verification |

## Consequences

- `onech-aiapps` remains a thin Lambda runtime (`ARM_64`, `python3.14`) with binary wheels available on `aarch64-manylinux_2_28` and `x86_64-manylinux_2_28`.
- `onech-aiapps-cli` ships as a separate workspace distribution (`packages/aiapps-cli`) and is never bundled into Lambda runtime assets.
- All four packages use permissive licences approved in `licences.csv`.
