import { PolicyViolationError } from "./errors.js";

const TENANT_ID_PATTERN = /^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$/;

export interface SqlExecutor {
  query(sql: string, params?: readonly unknown[]): Promise<unknown> | unknown;
}

/**
 * Validates that a tenant identifier is non-empty and safe for RLS/S3/KMS scoping.
 */
export function assertValidTenantId(tenantId: string | null | undefined): string {
  if (tenantId === null || tenantId === undefined) {
    throw new PolicyViolationError("tenant_id is required and cannot be null or undefined.", {
      code: "ONECH_TENANT_REQUIRED",
      remediation: "Pass a non-empty tenant_id into tenantScope() to satisfy FORCE RLS.",
    });
  }
  const trimmed = tenantId.trim();
  if (!trimmed || !TENANT_ID_PATTERN.test(trimmed)) {
    throw new PolicyViolationError(
      `Invalid tenant_id '${tenantId}'. Expected 1..128 characters matching ${TENANT_ID_PATTERN.source}.`,
      {
        code: "ONECH_TENANT_INVALID",
        remediation: "Provide a valid alphanumeric/hyphen/underscore tenant identifier.",
      },
    );
  }
  return trimmed;
}

/**
 * Executes `fn` after binding transaction-local `app.tenant_id` via PostgreSQL `set_config(..., true)`.
 * Denies empty, null, or malformed tenant IDs with `PolicyViolationError`.
 */
export async function tenantScope<T>(
  executor: SqlExecutor,
  tenantId: string | null | undefined,
  fn: (scopedExecutor: SqlExecutor) => Promise<T> | T,
): Promise<T> {
  const validTenantId = assertValidTenantId(tenantId);
  await executor.query("SELECT set_config('app.tenant_id', $1, true)", [validTenantId]);
  try {
    return await fn(executor);
  } finally {
    await executor.query("SELECT set_config('app.tenant_id', '', true)", []);
  }
}
