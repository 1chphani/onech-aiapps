"""Authenticated principal model (`M2-AUTH`)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

__all__ = ["AuthSource", "Principal"]

AuthSource = Literal["cognito_native", "cognito_federated", "oidc_direct_api", "m2m"]


@dataclass(frozen=True, slots=True)
class Principal:
    """Immutable identity resolved from a verified JWT."""

    user_id: str
    roles: tuple[str, ...] = ()
    groups: tuple[str, ...] = ()
    auth_source: AuthSource = "cognito_native"
    tenant_id: str = "default"
    email: str | None = None

    def has_role(self, role: str) -> bool:
        """Return True if the principal holds the exact role."""
        return role in self.roles

    def has_any_role(self, required: Iterable[str]) -> bool:
        """Return True if the principal holds at least one of the required roles."""
        return any(role in self.roles for role in required)
