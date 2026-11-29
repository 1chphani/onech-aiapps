# Decision 0001: Pooled Control Plane as Default Tenancy Mode

- **Status:** applied
- **Date:** 2026-11-29
- **Owner:** @Ramakrishna Phani

## Context

The initial `onech-aiapps` spec defaulted `aiapps.tenancy.mode` to `single` (one standalone deployment per customer AWS account) and deferred `pooled` tenancy and the `ControlPlane` construct to Phase 3.

## Decision

Make **`pooled` (with the 1CloudHub `ControlPlane` construct)** the default tenancy mode (`aiapps.tenancy.mode: pooled`):

1. **Plane A (Pooled Control Plane — Default)**: 1CloudHub operates a shared `ControlPlane` in `ap-southeast-1` handling the global tenant registry, audited tenant onboarding, Entra/IdP tenant routing, cross-tenant metering, and server-side quota enforcement.
2. **Plane B (Data Plane — Pooled or BYOA)**:
   - Default: Pooled Data Plane with `tenant_id` + `FORCE ROW LEVEL SECURITY` (`db.tenant_scope()` using `SET LOCAL` and denying `NULL` tenant), per-tenant S3 prefixes + KMS encryption contexts, and KB tenant ACL filters.
   - Customer-account option (`byoa: true`): Deploys the tenant's Data Plane in the customer's own AWS account, linked to the pooled `ControlPlane`.
3. **Opt-in Dedicated Modes**: `multi_company` (multiple BUs in one customer account) and `single` (standalone dedicated customer account without `ControlPlane`) remain supported opt-in modes for deals that require standalone account isolation or throwaway POCs.

## Consequences

- `onech.aiapps.db` (`tenant_scope`, `FORCE RLS`, `NOBYPASSRLS` app role), `onech.aiapps.tenancy`, and the `ControlPlane` CDK construct move into **Phase 1** core scope; `byoa: true` cross-account data plane linking remains in Phase 3.
- Tenant isolation tests (cross-tenant probe suite + `NULL`-tenant denial) run as part of Phase 1 quality gates.
- Residency, KMS, and regulatory evidence rules continue to apply per tenant in all modes.
