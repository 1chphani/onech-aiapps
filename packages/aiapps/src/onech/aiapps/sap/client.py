"""SAP ERP OData & Business One client with injectable transport and idempotency (`M10-SAP`)."""

from __future__ import annotations

import importlib
from collections.abc import Mapping
from typing import Any, Literal, Protocol, cast
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, Field

from onech.aiapps.errors import ConfigError, ExternalServiceError

__all__ = [
    "B1Session",
    "HttpxSapTransport",
    "IdempotencyStore",
    "InMemoryIdempotencyStore",
    "SapClient",
    "SapKind",
    "SapPostResult",
    "SapResponse",
    "SapTransport",
    "WriteMode",
    "client",
]

SapKind = Literal["ecc_btp_proxy", "s4_odata", "b1"]
WriteMode = Literal["prefill", "post"]

_VALID_SAP_KINDS: tuple[str, ...] = ("ecc_btp_proxy", "s4_odata", "b1")
_VALID_WRITE_MODES: tuple[str, ...] = ("prefill", "post")


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SapResponse(_StrictModel):
    """Normalized HTTP/OData response returned by a `SapTransport`."""

    status_code: int
    body: dict[str, Any] = Field(default_factory=dict)
    headers: dict[str, str] = Field(default_factory=dict)


class SapTransport(Protocol):
    """Injectable HTTP/OData transport protocol so unit tests run 100% offline."""

    def request(
        self,
        method: str,
        url: str,
        *,
        params: Mapping[str, str] | None = None,
        json_body: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> SapResponse: ...


class HttpxSapTransport:
    """Default `httpx`-backed transport (imports `httpx` lazily so `[sap]` stays optional)."""

    def __init__(self, *, timeout_seconds: float = 30.0) -> None:
        self._timeout = timeout_seconds

    def request(
        self,
        method: str,
        url: str,
        *,
        params: Mapping[str, str] | None = None,
        json_body: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> SapResponse:
        try:
            httpx_mod: Any = importlib.import_module("httpx")
        except ImportError as exc:
            raise ConfigError(
                "The optional `onech-aiapps[sap]` extra (`httpx`) is required for live SAP HTTP calls.",
                code="ONECH_SAP_EXTRA_MISSING",
                remediation="Install `onech-aiapps[sap]` or inject a custom `SapTransport`.",
            ) from exc

        try:
            response: Any = httpx_mod.request(
                method=method,
                url=url,
                params=dict(params) if params else None,
                json=dict(json_body) if json_body is not None else None,
                headers=dict(headers) if headers else None,
                timeout=self._timeout,
            )
        except Exception as exc:
            raise ExternalServiceError(
                f"SAP transport request failed: {exc}",
                code="ONECH_SAP_TRANSPORT_ERROR",
            ) from exc

        try:
            parsed: Any = response.json()
            body: dict[str, Any] = (
                cast(dict[str, Any], parsed) if isinstance(parsed, dict) else {"value": parsed}
            )
        except ValueError:
            body = {"raw": str(response.text)}
        raw_headers: Mapping[Any, Any] = response.headers
        return SapResponse(
            status_code=int(response.status_code),
            body=body,
            headers={str(k): str(v) for k, v in raw_headers.items()},
        )


class SapPostResult(_StrictModel):
    """Typed result of an idempotent SAP prefill (park) or post operation."""

    sap_document_number: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    kind: SapKind
    write_mode: WriteMode
    status: Literal["parked", "posted"]
    idempotent_replay: bool = False
    raw: dict[str, Any] = Field(default_factory=dict)


class B1Session(_StrictModel):
    """Active SAP Business One Service Layer session."""

    session_id: str = Field(min_length=1)
    route_id: str | None = None
    company_db: str | None = None


class IdempotencyStore(Protocol):
    """Idempotency cache keyed by `(operation, document_id)` to prevent SAP double-posting."""

    def get(self, operation: str, document_id: str) -> SapPostResult | None: ...

    def put(self, operation: str, document_id: str, result: SapPostResult) -> None: ...


class InMemoryIdempotencyStore:
    """In-memory `IdempotencyStore` keyed by `(operation, document_id)`."""

    def __init__(self) -> None:
        self._records: dict[tuple[str, str], SapPostResult] = {}

    def get(self, operation: str, document_id: str) -> SapPostResult | None:
        return self._records.get((operation, document_id))

    def put(self, operation: str, document_id: str, result: SapPostResult) -> None:
        self._records[(operation, document_id)] = result


def _format_odata_literal(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    escaped = str(value).replace("'", "''")
    return f"'{escaped}'"


def _build_odata_filter(filters: Mapping[str, Any] | None) -> str | None:
    if not filters:
        return None
    clauses = [f"{key} eq {_format_odata_literal(filters[key])}" for key in sorted(filters.keys())]
    return " and ".join(clauses)


def _extract_sap_error_message(body: Mapping[str, Any]) -> str:
    err: Any = body.get("error")
    if isinstance(err, dict):
        err_dict = cast(dict[str, Any], err)
        msg: Any = err_dict.get("message")
        if isinstance(msg, dict):
            msg_dict = cast(dict[str, Any], msg)
            val = msg_dict.get("value")
            if isinstance(val, str):
                return val
        if isinstance(msg, str):
            return msg
    if isinstance(body.get("message"), str):
        return str(body["message"])
    return "SAP request failed."


def _unwrap_odata_entity(body: Mapping[str, Any]) -> dict[str, Any]:
    inner: Any = body.get("d")
    if isinstance(inner, dict):
        return dict(cast(dict[str, Any], inner))
    return dict(body)


def _unwrap_odata_collection(body: Mapping[str, Any]) -> list[dict[str, Any]]:
    inner: Any = body.get("d")
    if isinstance(inner, dict):
        inner_dict = cast(dict[str, Any], inner)
        results: Any = inner_dict.get("results")
        if isinstance(results, list):
            return [
                dict(cast(dict[str, Any], item))
                for item in cast(list[Any], results)
                if isinstance(item, dict)
            ]
    val: Any = body.get("value")
    if isinstance(val, list):
        return [
            dict(cast(dict[str, Any], item))
            for item in cast(list[Any], val)
            if isinstance(item, dict)
        ]
    return []


def _extract_sap_document_number(body: Mapping[str, Any]) -> str:
    entity = _unwrap_odata_entity(body)
    for key in (
        "SupplierInvoice",
        "AccountingDocument",
        "JournalEntry",
        "DocumentNumber",
        "DocNum",
        "DocEntry",
        "JdtNum",
        "Number",
    ):
        val = entity.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    raise ExternalServiceError(
        "SAP response did not include a recognizable document number.",
        code="ONECH_SAP_RESPONSE_INVALID",
        remediation="Verify the SAP OData/B1 service response payload schema.",
    )


class SapClient:
    """Typed SAP ERP client supporting `ecc_btp_proxy`, `s4_odata`, and `b1`."""

    def __init__(
        self,
        kind: SapKind,
        *,
        base_url: str,
        transport: SapTransport | None = None,
        idempotency_store: IdempotencyStore | None = None,
        company_db: str | None = None,
        username: str | None = None,
        credential: str | None = None,
    ) -> None:
        if kind not in _VALID_SAP_KINDS:
            raise ConfigError(
                f"Unsupported SAP kind {kind!r}.",
                code="ONECH_SAP_KIND_INVALID",
                valid_values=list(_VALID_SAP_KINDS),
            )
        if not base_url.strip():
            raise ConfigError(
                "base_url must be a non-empty URL.",
                code="ONECH_SAP_BASE_URL_INVALID",
            )
        self.kind: SapKind = kind
        self.base_url: str = base_url.rstrip("/")
        self._transport: SapTransport = transport if transport is not None else HttpxSapTransport()
        self._idempotency: IdempotencyStore = (
            idempotency_store if idempotency_store is not None else InMemoryIdempotencyStore()
        )
        self._company_db = company_db
        self._username = username
        self._credential = credential
        self._b1_active_session: B1Session | None = None

    def _prefix(self) -> str:
        if self.kind == "ecc_btp_proxy":
            return f"{self.base_url}/btp/odata"
        if self.kind == "b1":
            return f"{self.base_url}/b1s/v1"
        return self.base_url

    def _default_headers(self, extra: Mapping[str, str] | None = None) -> dict[str, str]:
        headers: dict[str, str] = {"Accept": "application/json"}
        if self.kind == "b1" and self._b1_active_session is not None:
            cookie = f"B1SESSION={self._b1_active_session.session_id}"
            if self._b1_active_session.route_id:
                cookie = f"{cookie}; ROUTEID={self._b1_active_session.route_id}"
            headers["Cookie"] = cookie
        if extra:
            headers.update(extra)
        return headers

    def _send(
        self,
        method: str,
        url: str,
        *,
        params: Mapping[str, str] | None = None,
        json_body: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> SapResponse:
        response = self._transport.request(
            method,
            url,
            params=params,
            json_body=json_body,
            headers=self._default_headers(headers),
        )
        if response.status_code >= 400:
            sap_msg = _extract_sap_error_message(response.body)
            raise ExternalServiceError(
                f"SAP {self.kind} {method} {url} failed ({response.status_code}): {sap_msg}",
                code="ONECH_SAP_REQUEST_FAILED",
                http_status=response.status_code,
                retryable=response.status_code >= 500 or response.status_code == 429,
                remediation="Inspect the SAP error message and verify payload/permissions.",
            )
        return response

    def read_po(self, po_number: str) -> dict[str, Any]:
        """Read a Purchase Order by number across `ecc_btp_proxy`, `s4_odata`, or `b1`."""
        clean_po = po_number.strip()
        if not clean_po:
            raise ConfigError(
                "po_number must be non-empty.",
                code="ONECH_SAP_PO_INVALID",
            )
        encoded = quote(clean_po, safe="")
        if self.kind == "b1":
            url = f"{self._prefix()}/PurchaseOrders({encoded})"
        else:
            url = f"{self._prefix()}/API_PURCHASEORDER_PROCESS_SRV/A_PurchaseOrder('{encoded}')"
        resp = self._send("GET", url)
        return _unwrap_odata_entity(resp.body)

    def lookup(
        self,
        entity: str,
        filters: Mapping[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Query an SAP OData or Business One entity collection with optional equality filters."""
        clean_entity = entity.strip().lstrip("/")
        if not clean_entity:
            raise ConfigError(
                "entity must be non-empty.",
                code="ONECH_SAP_ENTITY_INVALID",
            )
        url = f"{self._prefix()}/{clean_entity}"
        odata_filter = _build_odata_filter(filters)
        params = {"$filter": odata_filter} if odata_filter else None
        resp = self._send("GET", url, params=params)
        return _unwrap_odata_collection(resp.body)

    def _validate_write_args(self, document_id: str, write_mode: WriteMode) -> str:
        clean_doc = document_id.strip()
        if not clean_doc:
            raise ConfigError(
                "document_id must be a non-empty idempotency key.",
                code="ONECH_SAP_DOCUMENT_ID_INVALID",
            )
        if write_mode not in _VALID_WRITE_MODES:
            raise ConfigError(
                f"Unsupported write_mode {write_mode!r}.",
                code="ONECH_SAP_WRITE_MODE_INVALID",
                valid_values=list(_VALID_WRITE_MODES),
            )
        return clean_doc

    def post_supplier_invoice(
        self,
        document_id: str,
        payload: Mapping[str, Any],
        *,
        write_mode: WriteMode = "prefill",
    ) -> SapPostResult:
        """Park (`prefill`) or post (`post`) a supplier invoice idempotently on `document_id`."""
        clean_doc = self._validate_write_args(document_id, write_mode)
        existing = self._idempotency.get("supplier_invoice", clean_doc)
        if existing is not None:
            return existing.model_copy(update={"idempotent_replay": True})

        body = dict(payload)
        if self.kind == "b1":
            endpoint = "Drafts" if write_mode == "prefill" else "PurchaseInvoices"
            url = f"{self._prefix()}/{endpoint}"
            if write_mode == "prefill":
                body.setdefault("DocObjectCode", "oPurchaseInvoices")
        else:
            url = f"{self._prefix()}/API_SUPPLIERINVOICE_PROCESS_SRV/A_SupplierInvoice"
            # SAP S/4 & ECC BTP OData: status "A" = Parked (prefill), "5" = Posted
            body.setdefault("SupplierInvoiceStatus", "A" if write_mode == "prefill" else "5")

        resp = self._send(
            "POST",
            url,
            json_body=body,
            headers={"X-Idempotency-Key": clean_doc},
        )
        sap_doc_no = _extract_sap_document_number(resp.body)
        result = SapPostResult(
            sap_document_number=sap_doc_no,
            document_id=clean_doc,
            kind=self.kind,
            write_mode=write_mode,
            status="parked" if write_mode == "prefill" else "posted",
            idempotent_replay=False,
            raw=_unwrap_odata_entity(resp.body),
        )
        self._idempotency.put("supplier_invoice", clean_doc, result)
        return result

    def post_journal(
        self,
        document_id: str,
        payload: Mapping[str, Any],
        *,
        write_mode: WriteMode = "prefill",
    ) -> SapPostResult:
        """Park (`prefill`) or post (`post`) a journal entry idempotently on `document_id`."""
        clean_doc = self._validate_write_args(document_id, write_mode)
        existing = self._idempotency.get("journal", clean_doc)
        if existing is not None:
            return existing.model_copy(update={"idempotent_replay": True})

        body = dict(payload)
        if self.kind == "b1":
            endpoint = "JournalVouchersService_Add" if write_mode == "prefill" else "JournalEntries"
            url = f"{self._prefix()}/{endpoint}"
        else:
            url = f"{self._prefix()}/API_JOURNALENTRY_SRV/A_JournalEntry"
            body.setdefault("DocumentStatus", "PARKED" if write_mode == "prefill" else "POSTED")

        resp = self._send(
            "POST",
            url,
            json_body=body,
            headers={"X-Idempotency-Key": clean_doc},
        )
        sap_doc_no = _extract_sap_document_number(resp.body)
        result = SapPostResult(
            sap_document_number=sap_doc_no,
            document_id=clean_doc,
            kind=self.kind,
            write_mode=write_mode,
            status="parked" if write_mode == "prefill" else "posted",
            idempotent_replay=False,
            raw=_unwrap_odata_entity(resp.body),
        )
        self._idempotency.put("journal", clean_doc, result)
        return result

    def b1_session(
        self,
        *,
        company_db: str | None = None,
        username: str | None = None,
        credential: str | None = None,
    ) -> B1Session:
        """Open a SAP Business One Service Layer session (`kind='b1'` only)."""
        if self.kind != "b1":
            raise ConfigError(
                f"b1_session() is only supported for kind='b1', got {self.kind!r}.",
                code="ONECH_SAP_B1_ONLY",
            )
        db = company_db or self._company_db
        user = username or self._username
        cred = credential or self._credential
        login_body: dict[str, Any] = {}
        if db:
            login_body["CompanyDB"] = db
        if user:
            login_body["UserName"] = user
        if cred:
            login_body["Password"] = cred

        resp = self._send("POST", f"{self._prefix()}/Login", json_body=login_body)
        session_id = resp.body.get("SessionId")
        if not isinstance(session_id, str) or not session_id.strip():
            raise ExternalServiceError(
                "SAP Business One Login response did not contain a SessionId.",
                code="ONECH_SAP_B1_LOGIN_FAILED",
            )
        route_id = resp.headers.get("ROUTEID") or resp.body.get("RouteId")
        session = B1Session(
            session_id=session_id.strip(),
            route_id=str(route_id) if route_id is not None else None,
            company_db=db,
        )
        self._b1_active_session = session
        return session

    def b1_post(
        self,
        document_id: str,
        entity: str,
        payload: Mapping[str, Any],
        *,
        write_mode: WriteMode = "prefill",
    ) -> SapPostResult:
        """Idempotently post an entity to SAP Business One Service Layer (`kind='b1'` only)."""
        if self.kind != "b1":
            raise ConfigError(
                f"b1_post() is only supported for kind='b1', got {self.kind!r}.",
                code="ONECH_SAP_B1_ONLY",
            )
        clean_doc = self._validate_write_args(document_id, write_mode)
        clean_entity = entity.strip().lstrip("/")
        if not clean_entity:
            raise ConfigError(
                "entity must be non-empty.",
                code="ONECH_SAP_ENTITY_INVALID",
            )

        op_key = f"b1:{clean_entity}"
        existing = self._idempotency.get(op_key, clean_doc)
        if existing is not None:
            return existing.model_copy(update={"idempotent_replay": True})

        resp = self._send(
            "POST",
            f"{self._prefix()}/{clean_entity}",
            json_body=dict(payload),
            headers={"X-Idempotency-Key": clean_doc},
        )
        sap_doc_no = _extract_sap_document_number(resp.body)
        result = SapPostResult(
            sap_document_number=sap_doc_no,
            document_id=clean_doc,
            kind="b1",
            write_mode=write_mode,
            status="parked" if write_mode == "prefill" else "posted",
            idempotent_replay=False,
            raw=_unwrap_odata_entity(resp.body),
        )
        self._idempotency.put(op_key, clean_doc, result)
        return result


def client(
    kind: SapKind,
    *,
    base_url: str,
    transport: SapTransport | None = None,
    idempotency_store: IdempotencyStore | None = None,
    company_db: str | None = None,
    username: str | None = None,
    credential: str | None = None,
) -> SapClient:
    """Create a typed `SapClient` for `ecc_btp_proxy`, `s4_odata`, or `b1`."""
    return SapClient(
        kind,
        base_url=base_url,
        transport=transport,
        idempotency_store=idempotency_store,
        company_db=company_db,
        username=username,
        credential=credential,
    )
