---
id: "0003"
title: Risk-tiered autonomous merge and deploy with proof-of-outcome evidence
status: applied
date: 2026-11-29
workstream: p1-w1
superseded_by: null
---

# 0003: Risk-Tiered Autonomous Merge & Deploy with Proof-of-Outcome Evidence

## Context
`docs/spec.md` ("Agentic development") currently requires manual human approval for every new recipe PR, spec change, and production deploy. We want hands-free PR merges and deployments without weakening security, residency, or quality invariants—replacing manual clicks with machine-verifiable **proof of outcome**.

## Decision
Adopt a three-tier autonomous delivery policy enforced by GitHub Rulesets, Merge Queue, signed `evidence.json` attestations, and least-privilege AWS OIDC roles:

- **Tier 0 — Protected Invariants (Human CODEOWNERS Required):**
  Changes touching `.github/workflows/`, `scripts/check_egm.py`, `scripts/agent_hook_guard.py`, `infra/bootstrap/`, `tests/`, `evals/golden/`, `policy.yaml`, `licences.csv`, `contracts/` (without version bump), or `cdk-nag` suppressions cannot auto-merge. Agent `PreToolUse` hooks block direct edits to these paths.
- **Tier 1 — Bounded Code & Design PRs (Auto-Merge via Merge Queue):**
  PRs outside Tier 0 auto-merge once GitHub Merge Queue validates the merge candidate and emits a commit-bound `evidence.json` attestation proving:
  1. L0–L5 deterministic gates green (`onech aiapps gate`, `scripts/check_egm.py`).
  2. Assertion-count and coverage floors did not drop.
  3. CLI determinism (run-twice byte-identical JSON) and region/residency checks pass.
  4. Independent read-only verifier agent (isolated context) reports zero blocking findings (advisory/blocking only; never bypasses branch protection).
- **Tier 2 — Autonomous Deploy (Sandbox → Staging → Prod):**
  Deploys run only via environment-scoped GitHub OIDC roles bound to `SandboxPermissionBoundary` (including CDK `CloudFormationExecutionRole`), gated by:
  1. Verified `evidence.json` attestation matching `GITHUB_SHA`.
  2. Machine-parsed `cdk diff` proving zero IAM escalations, zero KMS/RDS/S3 deletions, and zero cross-region resources (exit `15` otherwise).
  3. CloudFormation Rollback Triggers (CloudWatch error/429/latency/budget alarms) for zero-touch rollback.
  4. Post-deploy proof: `onech aiapps preflight` = `ok`, synthetic smoke tests, and golden-set evals (`K >= 3`, 95% Wilson CI lower bound >= target, `false_posts == 0`).

## Alternatives Considered
- **Manual approval on every PR/deploy**: High bottleneck; relies on human skimming rather than cryptographic proof.
- **Unrestricted AI auto-merge**: Vulnerable to test weakening, stale-green merges, and closed-loop self-approval.

## Consequences
- Requires updating `docs/spec.md` ("Humans approve" table) once this decision moves from `proposed` to `taken` -> `applied`.
- Adds `.github/CODEOWNERS`, `scripts/emit_evidence.py`, `scripts/agent_hook_guard.py`, `.claude/settings.json`, and hardened OIDC roles in `infra/bootstrap/github-oidc-sandbox.yaml`.
