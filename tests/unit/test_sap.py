"""Unit tests for `onech.aiapps.sap` (`M10-SAP`): mock OData/B1 transport, write modes, and idempotency."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import pytest

from onech.aiapps.errors import ConfigError, ExternalServiceError
from onech.aiapps.sap import SapResponse, client


@dataclass
class RecordedCall:
    method: str
    url: str
    params: dict[str, str] | None
    json_body: dict[str, Any] | None
    headers: dict[str, str] | None


class FakeSapTransport:
    """Offline in-memory `SapTransport` recording requests and returning queued responses."""

    def __init__(self, responses: list[SapResponse]) -> None:
        self._responses = list(responses)
        self.calls: list[RecordedCall] = []

    def request(
        self,
        method: str,
        url: str,
        *,
        params: Mapping[str, str] | None = None,
        json_body: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> SapResponse:
        self.calls.append(
            RecordedCall(
                method=method,
                url=url,
                params=dict(params) if params is not None else None,
                json_body=dict(json_body) if json_body is not None else None,
                headers=dict(headers) if headers is not None else None,
            )
        )
        assert self._responses, f"Unexpected SAP transport call: {method} {url}"
        return self._responses.pop(0)


@pytest.mark.parametrize(
    ("kind", "expected_url_fragment", "resp_body"),
    [
        (
            "s4_odata",
            "/API_PURCHASEORDER_PROCESS_SRV/A_PurchaseOrder('4500001234')",
            {"d": {"PurchaseOrder": "4500001234", "CompanyCode": "SG01"}},
        ),
        (
            "ecc_btp_proxy",
            "/btp/odata/API_PURCHASEORDER_PROCESS_SRV/A_PurchaseOrder('4500001234')",
            {"d": {"PurchaseOrder": "4500001234", "CompanyCode": "SG01"}},
        ),
        (
            "b1",
            "/b1s/v1/PurchaseOrders(4500001234)",
            {"DocNum": 4500001234, "CardCode": "V10000"},
        ),
    ],
)
def test_sap_read_po_all_three_kinds(
    kind: Any,
    expected_url_fragment: str,
    resp_body: dict[str, Any],
) -> None:
    transport = FakeSapTransport([SapResponse(status_code=200, body=resp_body)])
    sap = client(kind, base_url="https://sap.example.internal", transport=transport)

    po = sap.read_po("4500001234")
    assert len(transport.calls) == 1
    assert transport.calls[0].method == "GET"
    assert transport.calls[0].url.endswith(expected_url_fragment)
    assert po.get("PurchaseOrder") == "4500001234" or po.get("DocNum") == 4500001234


def test_sap_lookup_odata_v2_and_v4_filters() -> None:
    v2_transport = FakeSapTransport(
        [
            SapResponse(
                status_code=200,
                body={"d": {"results": [{"Supplier": "S001", "Country": "SG"}]}},
            )
        ]
    )
    s4 = client("s4_odata", base_url="https://s4.example.internal", transport=v2_transport)
    rows = s4.lookup("A_Supplier", {"Country": "SG", "IsActive": True})
    assert rows == [{"Supplier": "S001", "Country": "SG"}]
    assert v2_transport.calls[0].params == {"$filter": "Country eq 'SG' and IsActive eq true"}

    b1_transport = FakeSapTransport(
        [
            SapResponse(
                status_code=200,
                body={"value": [{"CardCode": "V001", "CardType": "cSupplier"}]},
            )
        ]
    )
    b1 = client("b1", base_url="https://b1.example.internal", transport=b1_transport)
    b1_rows = b1.lookup("BusinessPartners", {"CardType": "cSupplier"})
    assert b1_rows == [{"CardCode": "V001", "CardType": "cSupplier"}]
    assert b1_transport.calls[0].url == "https://b1.example.internal/b1s/v1/BusinessPartners"


def test_sap_post_supplier_invoice_prefill_vs_post_and_idempotency() -> None:
    transport = FakeSapTransport(
        [
            SapResponse(status_code=201, body={"d": {"SupplierInvoice": "5105600001"}}),
            SapResponse(status_code=201, body={"d": {"SupplierInvoice": "5105600002"}}),
        ]
    )
    sap = client("ecc_btp_proxy", base_url="https://btp.example.internal", transport=transport)

    # 1. Prefill (park)
    parked = sap.post_supplier_invoice(
        "doc_inv_01",
        {"CompanyCode": "SG01", "InvoiceGrossAmount": "1284.00"},
        write_mode="prefill",
    )
    assert parked.sap_document_number == "5105600001"
    assert parked.status == "parked"
    assert parked.idempotent_replay is False
    assert transport.calls[0].json_body is not None
    assert transport.calls[0].json_body["SupplierInvoiceStatus"] == "A"
    assert transport.calls[0].headers is not None
    assert transport.calls[0].headers["X-Idempotency-Key"] == "doc_inv_01"

    # 2. Idempotent replay on same document_id MUST NOT call transport again
    replayed = sap.post_supplier_invoice(
        "doc_inv_01",
        {"CompanyCode": "SG01", "InvoiceGrossAmount": "1284.00"},
        write_mode="prefill",
    )
    assert replayed.sap_document_number == "5105600001"
    assert replayed.idempotent_replay is True
    assert len(transport.calls) == 1

    # 3. Distinct document_id with write_mode="post"
    posted = sap.post_supplier_invoice(
        "doc_inv_02",
        {"CompanyCode": "SG01", "InvoiceGrossAmount": "2500.00"},
        write_mode="post",
    )
    assert posted.sap_document_number == "5105600002"
    assert posted.status == "posted"
    assert posted.idempotent_replay is False
    assert transport.calls[1].json_body is not None
    assert transport.calls[1].json_body["SupplierInvoiceStatus"] == "5"


def test_sap_post_journal_idempotency() -> None:
    transport = FakeSapTransport(
        [SapResponse(status_code=201, body={"d": {"AccountingDocument": "1900000042"}})]
    )
    sap = client("s4_odata", base_url="https://s4.example.internal", transport=transport)

    first = sap.post_journal("doc_je_01", {"CompanyCode": "SG01"}, write_mode="post")
    second = sap.post_journal("doc_je_01", {"CompanyCode": "SG01"}, write_mode="post")

    assert first.sap_document_number == "1900000042"
    assert first.status == "posted"
    assert second.sap_document_number == "1900000042"
    assert second.idempotent_replay is True
    assert len(transport.calls) == 1


def test_sap_b1_session_and_b1_post_idempotency() -> None:
    transport = FakeSapTransport(
        [
            SapResponse(
                status_code=200,
                body={"SessionId": "b1-sess-001"},
                headers={"ROUTEID": ".node1"},
            ),
            SapResponse(status_code=201, body={"DocNum": 88001, "DocEntry": 42}),
        ]
    )
    b1 = client(
        "b1",
        base_url="https://b1.example.internal",
        transport=transport,
        company_db="SBODEMO_SG",
        username="manager",
    )

    session = b1.b1_session()
    assert session.session_id == "b1-sess-001"
    assert session.route_id == ".node1"

    first = b1.b1_post("doc_b1_01", "Drafts", {"CardCode": "V10000"}, write_mode="prefill")
    second = b1.b1_post("doc_b1_01", "Drafts", {"CardCode": "V10000"}, write_mode="prefill")

    assert first.sap_document_number == "88001"
    assert first.status == "parked"
    assert second.idempotent_replay is True
    assert len(transport.calls) == 2
    assert transport.calls[1].headers is not None
    assert "B1SESSION=b1-sess-001; ROUTEID=.node1" in transport.calls[1].headers["Cookie"]


def test_sap_b1_methods_rejected_on_non_b1_kind_and_error_translation() -> None:
    transport = FakeSapTransport(
        [
            SapResponse(
                status_code=400,
                body={"error": {"message": {"value": "PO 9999 not found"}}},
            )
        ]
    )
    s4 = client("s4_odata", base_url="https://s4.example.internal", transport=transport)

    with pytest.raises(ConfigError) as cfg_exc:
        s4.b1_session()
    assert cfg_exc.value.code == "ONECH_SAP_B1_ONLY"

    with pytest.raises(ExternalServiceError) as sap_exc:
        s4.read_po("9999")
    assert "PO 9999 not found" in sap_exc.value.cause
    assert sap_exc.value.http_status == 400
