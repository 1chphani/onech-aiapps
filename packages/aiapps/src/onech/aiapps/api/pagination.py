"""Cursor-based base64url pagination helper (`M3-API`)."""

from __future__ import annotations

import base64
import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, cast

from onech.aiapps.errors import ConfigError

__all__ = [
    "DEFAULT_PAGE_LIMIT",
    "MAX_PAGE_LIMIT",
    "Page",
    "paginate",
]

DEFAULT_PAGE_LIMIT = 50
MAX_PAGE_LIMIT = 200


@dataclass(frozen=True, slots=True)
class Page[T]:
    """Immutable page slice returned by `paginate()`."""

    items: tuple[T, ...]
    next_cursor: str | None
    limit: int
    total: int

    def to_dict(self) -> dict[str, Any]:
        """Serialize page to a JSON-friendly dictionary."""
        return {
            "items": list(self.items),
            "next_cursor": self.next_cursor,
            "limit": self.limit,
            "total": self.total,
        }


def _encode_cursor(offset: int) -> str:
    raw = json.dumps({"offset": offset}, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_cursor(cursor: str) -> int:
    if not cursor or not cursor.strip():
        raise ConfigError(
            "Pagination cursor must be a non-empty base64url token.",
            code="ONECH_PAGINATION_INVALID_CURSOR",
            http_status=400,
            doc_path="docs/spec.md",
        )
    padded = cursor + "=" * (-len(cursor) % 4)
    try:
        decoded = base64.b64decode(padded.encode("ascii"), altchars=b"-_", validate=True)
        payload = json.loads(decoded.decode("utf-8"))
    except Exception as exc:
        raise ConfigError(
            "Invalid pagination cursor.",
            code="ONECH_PAGINATION_INVALID_CURSOR",
            http_status=400,
            remediation="Pass an unmodified `next_cursor` token from a previous response.",
            doc_path="docs/spec.md",
        ) from exc

    if not isinstance(payload, dict):
        raise ConfigError(
            "Invalid pagination cursor payload.",
            code="ONECH_PAGINATION_INVALID_CURSOR",
            http_status=400,
            doc_path="docs/spec.md",
        )
    typed_payload = cast(dict[str, Any], payload)
    if set(typed_payload.keys()) != {"offset"}:
        raise ConfigError(
            "Invalid pagination cursor payload.",
            code="ONECH_PAGINATION_INVALID_CURSOR",
            http_status=400,
            doc_path="docs/spec.md",
        )
    offset: Any = typed_payload["offset"]
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise ConfigError(
            "Invalid pagination cursor offset.",
            code="ONECH_PAGINATION_INVALID_CURSOR",
            http_status=400,
            doc_path="docs/spec.md",
        )
    return offset


def paginate[T](
    items: Sequence[T],
    *,
    limit: int = DEFAULT_PAGE_LIMIT,
    cursor: str | None = None,
) -> Page[T]:
    """Paginate `items` with a base64url cursor and hard `MAX_PAGE_LIMIT` (200) cap."""
    if isinstance(limit, bool) or limit < 1:
        raise ConfigError(
            f"Pagination limit must be >= 1; got {limit!r}.",
            code="ONECH_PAGINATION_INVALID_LIMIT",
            http_status=400,
            doc_path="docs/spec.md",
        )

    effective_limit = min(limit, MAX_PAGE_LIMIT)
    offset = _decode_cursor(cursor) if cursor is not None else 0
    total = len(items)
    sliced = tuple(items[offset : offset + effective_limit])
    next_offset = offset + effective_limit
    next_cursor = _encode_cursor(next_offset) if next_offset < total else None

    return Page(
        items=sliced,
        next_cursor=next_cursor,
        limit=effective_limit,
        total=total,
    )
