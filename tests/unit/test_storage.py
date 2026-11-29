"""Unit tests for `onech.aiapps.storage` (`M4-STORAGE`) using moto S3."""

from __future__ import annotations

import base64
import json
from typing import Any

import boto3
import pytest
from moto import mock_aws

from onech.aiapps.errors import AuthError, MaxHopsExceededError, PolicyViolationError
from onech.aiapps.storage import (
    GENERATED_TAG_KEY,
    TENANT_META_KEY,
    StorageClient,
    kms_encryption_context,
    on_s3_event,
    presign_download,
    presign_upload,
    put_object,
    tenant_key,
)

BUCKET = "onech-test-ingest-bucket"
DUMMY_KMS_ARN = "arn:aws:kms:ap-southeast-1:123456789012:key/11111111-2222-3333-4444-555555555555"


@pytest.fixture
def s3_client() -> Any:
    with mock_aws():
        client = boto3.client("s3", region_name="ap-southeast-1")
        client.create_bucket(
            Bucket=BUCKET,
            CreateBucketConfiguration={"LocationConstraint": "ap-southeast-1"},
        )
        yield client


def test_tenant_key_scoping_and_isolation() -> None:
    assert tenant_key("acme", "invoices/inv-01.pdf") == "tenants/acme/invoices/inv-01.pdf"
    assert tenant_key("acme", "/invoices/inv-01.pdf") == "tenants/acme/invoices/inv-01.pdf"
    assert (
        tenant_key("acme", "tenants/acme/invoices/inv-01.pdf") == "tenants/acme/invoices/inv-01.pdf"
    )

    with pytest.raises(AuthError) as exc_info:
        tenant_key(None, "invoices/inv-01.pdf")
    assert exc_info.value.http_status == 403

    with pytest.raises(AuthError) as exc_blank:
        tenant_key("   ", "invoices/inv-01.pdf")
    assert exc_blank.value.http_status == 403

    with pytest.raises(AuthError) as exc_cross:
        tenant_key("acme", "tenants/globex/invoices/secret.pdf")
    assert exc_cross.value.http_status == 403

    with pytest.raises(AuthError) as exc_trav:
        tenant_key("acme", "../globex/secret.pdf")
    assert exc_trav.value.http_status == 403


def test_put_object_enforces_tenant_prefix_kms_and_metadata(s3_client: Any) -> None:
    result = put_object(
        BUCKET,
        "ingest/doc-01.pdf",
        b"%PDF-1.7 test",
        tenant_id="tenant-alpha",
        kms_key_arn=DUMMY_KMS_ARN,
        content_type="application/pdf",
        s3_client=s3_client,
    )

    assert result.key == "tenants/tenant-alpha/ingest/doc-01.pdf"
    assert result.tenant_id == "tenant-alpha"
    decoded_ctx = json.loads(base64.b64decode(result.encryption_context_b64).decode("utf-8"))
    assert decoded_ctx == {"tenant_id": "tenant-alpha"}
    assert result.encryption_context_b64 == kms_encryption_context("tenant-alpha")

    head = s3_client.head_object(Bucket=BUCKET, Key=result.key)
    assert head["ServerSideEncryption"] == "aws:kms"
    assert head["SSEKMSKeyId"] == DUMMY_KMS_ARN
    assert head["Metadata"][TENANT_META_KEY] == "tenant-alpha"

    tagging = s3_client.get_object_tagging(Bucket=BUCKET, Key=result.key)
    tag_map = {t["Key"]: t["Value"] for t in tagging["TagSet"]}
    assert tag_map["onech:tenant_id"] == "tenant-alpha"


def test_presign_upload_and_download_tenant_scoped(s3_client: Any) -> None:
    up = presign_upload(
        BUCKET,
        "landing/report.csv",
        tenant_id="tenant-beta",
        kms_key_arn=DUMMY_KMS_ARN,
        content_type="text/csv",
        s3_client=s3_client,
    )
    assert up.method == "PUT"
    assert up.key == "tenants/tenant-beta/landing/report.csv"
    assert "tenants/tenant-beta/landing/report.csv" in up.url
    assert up.required_headers["x-amz-server-side-encryption"] == "aws:kms"
    assert up.required_headers[f"x-amz-meta-{TENANT_META_KEY}"] == "tenant-beta"
    assert up.required_headers["x-amz-server-side-encryption-context"] == kms_encryption_context(
        "tenant-beta"
    )

    down = presign_download(
        BUCKET,
        "landing/report.csv",
        tenant_id="tenant-beta",
        s3_client=s3_client,
    )
    assert down.method == "GET"
    assert down.key == "tenants/tenant-beta/landing/report.csv"
    assert "tenants/tenant-beta/landing/report.csv" in down.url

    with pytest.raises(AuthError) as exc_info:
        presign_download(
            BUCKET,
            "tenants/tenant-alpha/landing/report.csv",
            tenant_id="tenant-beta",
            s3_client=s3_client,
        )
    assert exc_info.value.http_status == 403


def test_on_s3_event_ignores_generated_objects_via_moto_s3(s3_client: Any) -> None:
    storage = StorageClient(BUCKET, kms_key_arn=DUMMY_KMS_ARN, s3_client=s3_client)
    gen_obj = storage.put_object(
        "curated/output.json",
        '{"ok": true}',
        tenant_id="tenant-alpha",
        generated=True,
    )
    user_obj = storage.put_object(
        "ingest/input.pdf",
        b"raw-pdf",
        tenant_id="tenant-alpha",
        generated=False,
    )

    seen_keys: list[str] = []

    @on_s3_event(
        max_hops=5,
        trigger_prefix="ingest/",
        output_prefix="curated/",
        s3_client=s3_client,
    )
    def handle(event: dict[str, Any], _context: Any = None) -> list[str]:
        for rec in event["Records"]:
            seen_keys.append(rec["s3"]["object"]["key"])
        return seen_keys

    # Generated object alone is silently ignored (loop safety)
    gen_event = {
        "Records": [
            {
                "s3": {
                    "bucket": {"name": BUCKET},
                    "object": {"key": gen_obj.key},
                }
            }
        ]
    }
    assert handle(gen_event) is None
    assert seen_keys == []

    # Mixed batch processes only the non-generated object
    mixed_event = {
        "Records": [
            {"s3": {"bucket": {"name": BUCKET}, "object": {"key": gen_obj.key}}},
            {"s3": {"bucket": {"name": BUCKET}, "object": {"key": user_obj.key}}},
        ]
    }
    res = handle(mixed_event)
    assert res == [user_obj.key]

    # Verify S3 tag was also persisted on the generated object
    tagging = s3_client.get_object_tagging(Bucket=BUCKET, Key=gen_obj.key)
    tag_map = {t["Key"]: t["Value"] for t in tagging["TagSet"]}
    assert tag_map[GENERATED_TAG_KEY] == "true"


def test_on_s3_event_enforces_hop_count_and_disjoint_prefixes(s3_client: Any) -> None:
    with pytest.raises(PolicyViolationError) as overlap_exc:

        @on_s3_event(trigger_prefix="ingest/", output_prefix="ingest/derived/")
        def _bad_handler(event: dict[str, Any], _context: Any = None) -> Any:
            return event

    assert overlap_exc.value.code == "ONECH_S3_PREFIX_OVERLAP"

    storage = StorageClient(BUCKET, s3_client=s3_client)
    obj = storage.put_object(
        "ingest/looping.pdf",
        b"data",
        tenant_id="tenant-alpha",
        hop_count=4,
    )

    @on_s3_event(max_hops=3, trigger_prefix="ingest/", output_prefix="export/", s3_client=s3_client)
    def handle(event: dict[str, Any], _context: Any = None) -> Any:
        return event

    event = {
        "Records": [
            {"s3": {"bucket": {"name": BUCKET}, "object": {"key": obj.key}}},
        ]
    }
    with pytest.raises(MaxHopsExceededError) as hop_exc:
        handle(event)
    assert hop_exc.value.code == "ONECH_MAX_HOPS_EXCEEDED"
