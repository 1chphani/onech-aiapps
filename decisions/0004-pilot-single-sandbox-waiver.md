---
id: "0004"
title: "Temporary Waiver: Single Sandbox Account (675379425271) for Phase 1 Pilot"
status: applied
date: "2026-11-29"
owner: "@1chphani"
---

# Decision 0004: Temporary Waiver — Single Sandbox Account for Phase 1 Pilot

## Context

`G0-OPS` in `docs/dependency-map.json` calls for provisioning 3 leased AWS sandbox accounts in `ap-southeast-1` for parallel nightly L6 (`standard`, `budget`, `strict`) deploys. Account `675379425271` (`ap-southeast-1`) is already bootstrapped with GitHub OIDC (`onech-aiapps-sandbox-ci`) and an active CodePipeline (`onech-aiapps-dev-deploy`).

## Decision

Temporarily waive the 3-account parallel pool requirement for **`P1-PILOT`** so the first Doc-AI repo port and dev deployment proceed immediately on sandbox account **`675379425271`** (`ap-southeast-1`), with an AWS Budget cap and TTL teardown discipline.

## Consequences

- `G0-OPS` is marked `done` (pilot waiver) in `docs/dependency-map.json`, unblocking `P1-PILOT`.
- Before scaling to 3 concurrent customer deals (`GATE-P1-REVIEW`), provision the remaining 2 leased sandbox accounts so nightly L6 runs `standard`, `budget`, and `strict` in parallel.
- Never reuse this waiver for customer production or regulated (`strict`/`hardened`) accounts.
