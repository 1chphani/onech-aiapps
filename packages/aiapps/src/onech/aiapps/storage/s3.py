"""Tenant-scoped S3 storage, KMS encryption context, presigned URLs, and loop-safe event triggers (`M4-STORAGE`)."""

from __future__ import annotations

import base64
import functools
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, cast
from urllib.parse import quote, unquote_plus

from onech.aiapps.errors import AuthError, MaxHopsExceededError, PolicyViolationError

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

TENANT_PREFIX_ROOT = "tenants"
TENANT_TAG_KEY = "onech:tenant_id"
TENANT_META_KEY = "onech-tenant-id"
GENERATED_TAG_KEY = "onech:generated"
GENERATED_META_KEY = "onech-generated"
HOP_COUNT_META_KEY = "onech-hop-count"


def _empty_str_dict() -> dict[str, str]:
    return {}


@dataclass(frozen=True)
class PresignedUrl:
    """Presigned S3 URL with tenant-scoped key and required upload headers."""

    url: str
    bucket: str
    key: str
    method: str
    expires_in: int
    required_headers: dict[str, str] = field(default_factory=_empty_str_dict)


@dataclass(frozen=True)
class PutObjectResult:
    """Result of a tenant-scoped SSE-KMS S3 object upload."""

    bucket: str
    key: str
    tenant_id: str
    etag: str | None
    version_id: str | None
    encryption_context_b64: str


def _validate_tenant_id(tenant_id: str | None) -> str:
    """Validate and normalize a non-empty, path-safe `tenant_id`."""
    if tenant_id is None or not tenant_id.strip():
        raise AuthError(
            "tenant_id must be a non-empty string; NULL or blank tenant is denied.",
            code="ONECH_TENANT_REQUIRED",
            http_status=403,
            remediation="Pass a validated non-empty tenant_id from the authenticated Principal.",
            doc_path="decisions/0001-pooled-control-plane-default.md",
        )
    normalized = tenant_id.strip()
    if "/" in normalized or "\\" in normalized or ".." in normalized:
        raise AuthError(
            f"tenant_id {normalized!r} contains forbidden path characters.",
            code="ONECH_TENANT_INVALID",
            http_status=403,
            remediation="Use a flat alphanumeric/hyphen tenant identifier without path separators.",
            doc_path="decisions/0001-pooled-control-plane-default.md",
        )
    return normalized


def tenant_key(tenant_id: str | None, key: str) -> str:
    """Resolve and enforce the canonical per-tenant S3 key `tenants/<tenant_id>/<key>`."""
    tid = _validate_tenant_id(tenant_id)
    cleaned = key.lstrip("/")
    if not cleaned:
        raise PolicyViolationError(
            "S3 object key must be non-empty.",
            code="ONECH_S3_KEY_EMPTY",
            remediation="Provide a non-empty object key relative to the tenant prefix.",
            doc_path="docs/deployment-architecture.md",
        )
    segments = [seg for seg in cleaned.split("/") if seg]
    if any(seg == ".." for seg in segments):
        raise AuthError(
            f"S3 object key {key!r} contains forbidden parent traversal segments.",
            code="ONECH_S3_PATH_TRAVERSAL",
            http_status=403,
            remediation="Use normalized relative keys without '..' segments.",
            doc_path="decisions/0001-pooled-control-plane-default.md",
        )

    expected_prefix = f"{TENANT_PREFIX_ROOT}/{tid}/"
    if cleaned.startswith(f"{TENANT_PREFIX_ROOT}/"):
        if not cleaned.startswith(expected_prefix):
            raise AuthError(
                f"Cross-tenant S3 key access denied for tenant {tid!r} on key {key!r}.",
                code="ONECH_CROSS_TENANT_S3_DENIED",
                http_status=403,
                remediation=f"Scope all object keys under {expected_prefix!r}.",
                doc_path="decisions/0001-pooled-control-plane-default.md",
            )
        return cleaned

    return f"{expected_prefix}{cleaned}"


def kms_encryption_context(tenant_id: str | None) -> str:
    """Build the base64-encoded KMS encryption context JSON `{"tenant_id": "<id>"}`."""
    tid = _validate_tenant_id(tenant_id)
    raw = json.dumps({"tenant_id": tid}, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return base64.b64encode(raw).decode("ascii")


def _default_s3_client(region: str = "ap-southeast-1") -> Any:
    import boto3  # type: ignore[import-untyped]

    boto_any: Any = boto3
    return boto_any.client("s3", region_name=region)


def _encode_tagging(tags: Mapping[str, str]) -> str:
    return "&".join(f"{quote(k, safe=':')}={quote(v, safe='')}" for k, v in tags.items())


class StorageClient:
    """Tenant-isolated S3 client enforcing SSE-KMS, encryption context, and tenant prefixes."""

    def __init__(
        self,
        bucket: str,
        *,
        kms_key_arn: str | None = None,
        region: str = "ap-southeast-1",
        s3_client: Any | None = None,
    ) -> None:
        if not bucket.strip():
            raise PolicyViolationError(
                "S3 bucket name must be non-empty.",
                code="ONECH_S3_BUCKET_EMPTY",
                remediation="Configure a valid S3 bucket name.",
            )
        self.bucket = bucket.strip()
        self.kms_key_arn = kms_key_arn
        self.region = region
        self._client: Any | None = s3_client

    @property
    def client(self) -> Any:
        if self._client is None:
            self._client = _default_s3_client(self.region)
        return self._client

    def put_object(
        self,
        key: str,
        body: bytes | str,
        *,
        tenant_id: str | None,
        content_type: str | None = None,
        metadata: Mapping[str, str] | None = None,
        generated: bool = False,
        hop_count: int | None = None,
    ) -> PutObjectResult:
        """Upload an object under `tenants/<tenant_id>/...` with SSE-KMS and tenant metadata/tags."""
        tid = _validate_tenant_id(tenant_id)
        scoped_key = tenant_key(tid, key)
        enc_ctx = kms_encryption_context(tid)

        merged_meta: dict[str, str] = dict(metadata) if metadata is not None else {}
        merged_meta[TENANT_META_KEY] = tid
        if generated:
            merged_meta[GENERATED_META_KEY] = "true"
        if hop_count is not None:
            merged_meta[HOP_COUNT_META_KEY] = str(hop_count)

        tags: dict[str, str] = {TENANT_TAG_KEY: tid}
        if generated:
            tags[GENERATED_TAG_KEY] = "true"

        payload = body.encode("utf-8") if isinstance(body, str) else body
        kwargs: dict[str, Any] = {
            "Bucket": self.bucket,
            "Key": scoped_key,
            "Body": payload,
            "ServerSideEncryption": "aws:kms",
            "SSEKMSEncryptionContext": enc_ctx,
            "Metadata": merged_meta,
            "Tagging": _encode_tagging(tags),
        }
        if self.kms_key_arn is not None:
            kwargs["SSEKMSKeyId"] = self.kms_key_arn
        if content_type is not None:
            kwargs["ContentType"] = content_type

        response: dict[str, Any] = self.client.put_object(**kwargs)
        return PutObjectResult(
            bucket=self.bucket,
            key=scoped_key,
            tenant_id=tid,
            etag=response.get("ETag"),
            version_id=response.get("VersionId"),
            encryption_context_b64=enc_ctx,
        )

    def presign_upload(
        self,
        key: str,
        *,
        tenant_id: str | None,
        expires_in: int = 900,
        content_type: str | None = None,
        metadata: Mapping[str, str] | None = None,
    ) -> PresignedUrl:
        """Generate a tenant-scoped presigned `PUT` URL enforcing SSE-KMS and tenant metadata."""
        tid = _validate_tenant_id(tenant_id)
        scoped_key = tenant_key(tid, key)
        enc_ctx = kms_encryption_context(tid)

        merged_meta: dict[str, str] = dict(metadata) if metadata is not None else {}
        merged_meta[TENANT_META_KEY] = tid

        params: dict[str, Any] = {
            "Bucket": self.bucket,
            "Key": scoped_key,
            "ServerSideEncryption": "aws:kms",
            "SSEKMSEncryptionContext": enc_ctx,
            "Metadata": merged_meta,
        }
        required_headers: dict[str, str] = {
            "x-amz-server-side-encryption": "aws:kms",
            "x-amz-server-side-encryption-context": enc_ctx,
            f"x-amz-meta-{TENANT_META_KEY}": tid,
        }
        if self.kms_key_arn is not None:
            params["SSEKMSKeyId"] = self.kms_key_arn
            required_headers["x-amz-server-side-encryption-aws-kms-key-id"] = self.kms_key_arn
        if content_type is not None:
            params["ContentType"] = content_type
            required_headers["Content-Type"] = content_type

        url: str = self.client.generate_presigned_url(
            "put_object",
            Params=params,
            ExpiresIn=expires_in,
        )
        return PresignedUrl(
            url=url,
            bucket=self.bucket,
            key=scoped_key,
            method="PUT",
            expires_in=expires_in,
            required_headers=required_headers,
        )

    def presign_download(
        self,
        key: str,
        *,
        tenant_id: str | None,
        expires_in: int = 900,
    ) -> PresignedUrl:
        """Generate a tenant-scoped presigned `GET` URL."""
        tid = _validate_tenant_id(tenant_id)
        scoped_key = tenant_key(tid, key)
        url: str = self.client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": scoped_key},
            ExpiresIn=expires_in,
        )
        return PresignedUrl(
            url=url,
            bucket=self.bucket,
            key=scoped_key,
            method="GET",
            expires_in=expires_in,
        )


def put_object(
    bucket: str,
    key: str,
    body: bytes | str,
    *,
    tenant_id: str | None,
    kms_key_arn: str | None = None,
    content_type: str | None = None,
    metadata: Mapping[str, str] | None = None,
    generated: bool = False,
    hop_count: int | None = None,
    region: str = "ap-southeast-1",
    s3_client: Any | None = None,
) -> PutObjectResult:
    """Module-level helper for tenant-scoped SSE-KMS S3 uploads."""
    storage = StorageClient(bucket, kms_key_arn=kms_key_arn, region=region, s3_client=s3_client)
    return storage.put_object(
        key,
        body,
        tenant_id=tenant_id,
        content_type=content_type,
        metadata=metadata,
        generated=generated,
        hop_count=hop_count,
    )


def presign_upload(
    bucket: str,
    key: str,
    *,
    tenant_id: str | None,
    kms_key_arn: str | None = None,
    expires_in: int = 900,
    content_type: str | None = None,
    metadata: Mapping[str, str] | None = None,
    region: str = "ap-southeast-1",
    s3_client: Any | None = None,
) -> PresignedUrl:
    """Module-level helper for tenant-scoped presigned `PUT` URLs."""
    storage = StorageClient(bucket, kms_key_arn=kms_key_arn, region=region, s3_client=s3_client)
    return storage.presign_upload(
        key,
        tenant_id=tenant_id,
        expires_in=expires_in,
        content_type=content_type,
        metadata=metadata,
    )


def presign_download(
    bucket: str,
    key: str,
    *,
    tenant_id: str | None,
    expires_in: int = 900,
    region: str = "ap-southeast-1",
    s3_client: Any | None = None,
) -> PresignedUrl:
    """Module-level helper for tenant-scoped presigned `GET` URLs."""
    storage = StorageClient(bucket, region=region, s3_client=s3_client)
    return storage.presign_download(key, tenant_id=tenant_id, expires_in=expires_in)


def _normalize_prefix(prefix: str) -> str:
    cleaned = prefix.strip().strip("/")
    return f"{cleaned}/" if cleaned else ""


def _prefixes_overlap(prefix_a: str, prefix_b: str) -> bool:
    norm_a = _normalize_prefix(prefix_a)
    norm_b = _normalize_prefix(prefix_b)
    if not norm_a or not norm_b:
        return True
    return norm_a == norm_b or norm_a.startswith(norm_b) or norm_b.startswith(norm_a)


def _as_str_mapping(value: Any) -> dict[str, Any] | None:
    if isinstance(value, Mapping):
        raw_map = cast(Mapping[Any, Any], value)
        return {str(k): v for k, v in raw_map.items()}
    return None


def _extract_record_bucket_key(record: Mapping[str, Any]) -> tuple[str | None, str | None]:
    s3_info = _as_str_mapping(record.get("s3"))
    if s3_info is not None:
        bucket_info = _as_str_mapping(s3_info.get("bucket"))
        object_info = _as_str_mapping(s3_info.get("object"))
        bucket = bucket_info.get("name") if bucket_info is not None else None
        raw_key = object_info.get("key") if object_info is not None else None
        key = unquote_plus(str(raw_key)) if raw_key is not None else None
        return (str(bucket) if bucket is not None else None, key)
    bucket_val = record.get("bucket")
    key_val = record.get("key")
    return (
        str(bucket_val) if bucket_val is not None else None,
        unquote_plus(str(key_val)) if key_val is not None else None,
    )


def _is_truthy_generated(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes"}
    return False


def _inspect_record_metadata_and_tags(
    record: Mapping[str, Any],
    s3_client: Any | None,
) -> tuple[dict[str, str], dict[str, str]]:
    metadata: dict[str, str] = {}
    tags: dict[str, str] = {}

    inline_meta = _as_str_mapping(record.get("metadata"))
    if inline_meta is not None:
        for k, v in inline_meta.items():
            metadata[k.lower()] = str(v)

    inline_tags = _as_str_mapping(record.get("tags"))
    if inline_tags is not None:
        for k, v in inline_tags.items():
            tags[k.lower()] = str(v)

    bucket, key = _extract_record_bucket_key(record)
    if s3_client is not None and bucket and key:
        try:
            head: dict[str, Any] = s3_client.head_object(Bucket=bucket, Key=key)
            for k, v in head.get("Metadata", {}).items():
                metadata[str(k).lower()] = str(v)
        except Exception:
            pass
        try:
            tagging: dict[str, Any] = s3_client.get_object_tagging(Bucket=bucket, Key=key)
            for item in tagging.get("TagSet", []):
                if "Key" in item and "Value" in item:
                    tags[str(item["Key"]).lower()] = str(item["Value"])
        except Exception:
            pass

    return metadata, tags


def _resolve_hop_count(
    event: Mapping[str, Any],
    record: Mapping[str, Any],
    metadata: Mapping[str, str],
) -> int:
    for candidate in (
        record.get("hop_count"),
        event.get("hop_count"),
        metadata.get("onech:hop_count"),
        metadata.get(HOP_COUNT_META_KEY),
    ):
        if candidate is not None:
            return int(candidate)
    return 0


def on_s3_event(
    *,
    max_hops: int = 10,
    trigger_prefix: str | None = None,
    output_prefix: str | None = None,
    s3_client: Any | None = None,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorator for loop-safe S3 event handlers.

    - Refuses overlapping `trigger_prefix` and `output_prefix` (`PolicyViolationError`).
    - Ignores objects tagged or annotated with `onech:generated=true`.
    - Enforces `hop_count <= max_hops` (`MaxHopsExceededError`).
    """
    if max_hops < 1:
        raise PolicyViolationError(
            f"max_hops must be >= 1, got {max_hops}.",
            code="ONECH_S3_MAX_HOPS_INVALID",
            remediation="Set max_hops to a positive integer (default 10).",
        )
    if (
        trigger_prefix is not None
        and output_prefix is not None
        and _prefixes_overlap(trigger_prefix, output_prefix)
    ):
        raise PolicyViolationError(
            f"Overlapping S3 trigger_prefix {trigger_prefix!r} and output_prefix {output_prefix!r} would cause an infinite trigger loop.",
            code="ONECH_S3_PREFIX_OVERLAP",
            remediation="Use disjoint prefixes (for example trigger_prefix='ingest/' and output_prefix='curated/').",
            doc_path="docs/deployment-architecture.md",
        )

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(func)
        def wrapper(event: dict[str, Any], context: Any = None) -> Any:
            records_raw = event.get("Records")
            has_records_list = isinstance(records_raw, list)
            records: list[Mapping[str, Any]] = []
            if has_records_list:
                for raw_item in cast(list[Any], records_raw):
                    mapped = _as_str_mapping(raw_item)
                    if mapped is not None:
                        records.append(mapped)
            else:
                records.append(event)

            active_records: list[Mapping[str, Any]] = []
            for record in records:
                metadata, tags = _inspect_record_metadata_and_tags(record, s3_client)

                if (
                    _is_truthy_generated(metadata.get(GENERATED_TAG_KEY))
                    or _is_truthy_generated(metadata.get(GENERATED_META_KEY))
                    or _is_truthy_generated(tags.get(GENERATED_TAG_KEY))
                    or _is_truthy_generated(tags.get(GENERATED_META_KEY))
                ):
                    continue

                hop_count = _resolve_hop_count(event, record, metadata)
                if hop_count > max_hops:
                    raise MaxHopsExceededError(
                        f"S3 event hop_count={hop_count} exceeds max_hops={max_hops}.",
                        code="ONECH_MAX_HOPS_EXCEEDED",
                        remediation="Break the cyclic S3 trigger or increase max_hops only after auditing pipeline termination.",
                        doc_path="docs/spec.md",
                    )

                active_records.append(record)

            if not active_records:
                return None

            if has_records_list:
                filtered_event = dict(event)
                filtered_event["Records"] = active_records
                return func(filtered_event, context)

            return func(event, context)

        return wrapper

    return decorator
