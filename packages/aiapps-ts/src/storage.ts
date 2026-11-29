import { assertValidTenantId } from "./db.js";
import { PolicyViolationError } from "./errors.js";

export interface S3PutObjectParams {
  Bucket: string;
  Key: string;
  Body: Uint8Array | string;
  ServerSideEncryption: "aws:kms";
  SSEKMSKeyId?: string;
  EncryptionContext: { tenant_id: string };
}

export interface S3GetObjectParams {
  Bucket: string;
  Key: string;
  EncryptionContext: { tenant_id: string };
}

export interface S3Transport {
  putObject(params: S3PutObjectParams): Promise<void>;
  getObject(params: S3GetObjectParams): Promise<Uint8Array | string | undefined>;
}

/**
 * Validates and builds a tenant-scoped S3 object key (`tenants/<tenant_id>/<key>`).
 * Rejects empty tenant IDs and any path traversal (`..`, leading `/`, `\`, or NUL bytes).
 */
export function tenantObjectKey(
  tenantId: string | null | undefined,
  objectKey: string,
): string {
  const validTenantId = assertValidTenantId(tenantId);

  if (!objectKey || objectKey.trim().length === 0) {
    throw new PolicyViolationError("S3 object key must be a non-empty relative path.", {
      code: "ONECH_STORAGE_KEY_EMPTY",
    });
  }

  if (
    objectKey.includes("\0") ||
    objectKey.includes("\\") ||
    objectKey.startsWith("/")
  ) {
    throw new PolicyViolationError(
      `Invalid S3 object key '${objectKey}': absolute paths, backslashes, and NUL bytes are forbidden.`,
      { code: "ONECH_STORAGE_PATH_TRAVERSAL" },
    );
  }

  const segments = objectKey.split("/");
  for (const segment of segments) {
    if (segment === "" || segment === "." || segment === "..") {
      throw new PolicyViolationError(
        `Path traversal or empty segment detected in S3 object key '${objectKey}'.`,
        { code: "ONECH_STORAGE_PATH_TRAVERSAL" },
      );
    }
  }

  return `tenants/${validTenantId}/${segments.join("/")}`;
}

/**
 * Returns the mandatory KMS EncryptionContext bound to `tenant_id`.
 */
export function kmsEncryptionContext(
  tenantId: string | null | undefined,
): { tenant_id: string } {
  const validTenantId = assertValidTenantId(tenantId);
  return { tenant_id: validTenantId };
}

/**
 * In-memory S3Transport for zero-AWS unit tests.
 */
export class InMemoryS3Transport implements S3Transport {
  readonly objects = new Map<string, S3PutObjectParams>();

  async putObject(params: S3PutObjectParams): Promise<void> {
    this.objects.set(`${params.Bucket}/${params.Key}`, params);
  }

  async getObject(params: S3GetObjectParams): Promise<Uint8Array | string | undefined> {
    const entry = this.objects.get(`${params.Bucket}/${params.Key}`);
    if (!entry) {
      return undefined;
    }
    if (entry.EncryptionContext.tenant_id !== params.EncryptionContext.tenant_id) {
      throw new PolicyViolationError("KMS EncryptionContext tenant_id mismatch.", {
        code: "ONECH_KMS_CONTEXT_MISMATCH",
      });
    }
    return entry.Body;
  }
}

export interface TenantStorageOptions {
  bucket: string;
  kmsKeyId?: string;
  transport: S3Transport;
}

/**
 * Tenant-isolated S3 storage wrapper enforcing `tenants/<tenant_id>/...` prefixing
 * and mandatory KMS `EncryptionContext: { tenant_id }`.
 */
export class TenantStorage {
  private readonly bucket: string;
  private readonly kmsKeyId?: string;
  private readonly transport: S3Transport;

  constructor(options: TenantStorageOptions) {
    this.bucket = options.bucket;
    this.kmsKeyId = options.kmsKeyId;
    this.transport = options.transport;
  }

  async put(
    tenantId: string | null | undefined,
    key: string,
    body: Uint8Array | string,
  ): Promise<string> {
    const scopedKey = tenantObjectKey(tenantId, key);
    const encryptionContext = kmsEncryptionContext(tenantId);
    await this.transport.putObject({
      Bucket: this.bucket,
      Key: scopedKey,
      Body: body,
      ServerSideEncryption: "aws:kms",
      SSEKMSKeyId: this.kmsKeyId,
      EncryptionContext: encryptionContext,
    });
    return scopedKey;
  }

  async get(
    tenantId: string | null | undefined,
    key: string,
  ): Promise<Uint8Array | string | undefined> {
    const scopedKey = tenantObjectKey(tenantId, key);
    const encryptionContext = kmsEncryptionContext(tenantId);
    return await this.transport.getObject({
      Bucket: this.bucket,
      Key: scopedKey,
      EncryptionContext: encryptionContext,
    });
  }
}
