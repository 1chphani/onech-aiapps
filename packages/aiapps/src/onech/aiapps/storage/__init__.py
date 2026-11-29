"""Tenant-isolated S3 storage helpers (`M4-STORAGE`)."""

from __future__ import annotations

from onech.aiapps.storage.s3 import (
    GENERATED_META_KEY,
    GENERATED_TAG_KEY,
    HOP_COUNT_META_KEY,
    TENANT_META_KEY,
    TENANT_PREFIX_ROOT,
    TENANT_TAG_KEY,
    PresignedUrl,
    PutObjectResult,
    StorageClient,
    kms_encryption_context,
    on_s3_event,
    presign_download,
    presign_upload,
    put_object,
    tenant_key,
)

__all__ = [
    "GENERATED_META_KEY",
    "GENERATED_TAG_KEY",
    "HOP_COUNT_META_KEY",
    "TENANT_META_KEY",
    "TENANT_PREFIX_ROOT",
    "TENANT_TAG_KEY",
    "PresignedUrl",
    "PutObjectResult",
    "StorageClient",
    "kms_encryption_context",
    "on_s3_event",
    "presign_download",
    "presign_upload",
    "put_object",
    "tenant_key",
]
