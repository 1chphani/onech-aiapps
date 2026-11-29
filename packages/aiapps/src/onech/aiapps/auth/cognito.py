"""Amazon Cognito User Pool administrative helpers (`M2-AUTH`)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import boto3  # pyright: ignore[reportMissingTypeStubs]
from botocore.exceptions import ClientError  # pyright: ignore[reportMissingTypeStubs]

from onech.aiapps.errors import ConfigError, ExternalServiceError

__all__ = ["CognitoAdmin"]


def _extract_email(attributes: list[dict[str, Any]] | None) -> str | None:
    if not attributes:
        return None
    for attr in attributes:
        if attr.get("Name") == "email":
            val = attr.get("Value")
            return str(val) if val is not None else None
    return None


def _normalize_user(user: dict[str, Any]) -> dict[str, Any]:
    return {
        "username": str(user.get("Username", "")),
        "email": _extract_email(user.get("Attributes")),
        "status": str(user.get("UserStatus", "")),
        "enabled": bool(user.get("Enabled", True)),
    }


class CognitoAdmin:
    """Thin administrative wrapper over `boto3` `cognito-idp` User Pool operations."""

    def __init__(
        self,
        user_pool_id: str,
        *,
        client: Any | None = None,
        region_name: str | None = None,
    ) -> None:
        if not user_pool_id.strip():
            raise ConfigError(
                "user_pool_id must be a non-empty string.",
                code="ONECH_COGNITO_POOL_ID_INVALID",
                doc_path="docs/spec.md",
            )
        self._user_pool_id = user_pool_id.strip()
        self._client: Any = (
            client if client is not None else boto3.client("cognito-idp", region_name=region_name)  # pyright: ignore[reportUnknownMemberType]
        )

    def list_users(
        self,
        *,
        limit: int = 60,
        pagination_token: str | None = None,
        filter_expr: str | None = None,
    ) -> dict[str, Any]:
        """List users in the configured Cognito User Pool."""
        kwargs: dict[str, Any] = {
            "UserPoolId": self._user_pool_id,
            "Limit": limit,
        }
        if pagination_token is not None:
            kwargs["PaginationToken"] = pagination_token
        if filter_expr is not None:
            kwargs["Filter"] = filter_expr

        try:
            response = self._client.list_users(**kwargs)
        except ClientError as exc:
            raise ExternalServiceError(
                "Failed to list Cognito users.",
                code="ONECH_COGNITO_LIST_FAILED",
                doc_path="docs/spec.md",
            ) from exc

        users = [_normalize_user(u) for u in response.get("Users", [])]
        return {
            "users": users,
            "next_token": response.get("PaginationToken"),
        }

    def invite(
        self,
        username: str,
        *,
        email: str,
        groups: Sequence[str] = (),
        temporary_password: str | None = None,
    ) -> dict[str, Any]:
        """Create and invite a Cognito user, optionally assigning initial groups."""
        kwargs: dict[str, Any] = {
            "UserPoolId": self._user_pool_id,
            "Username": username,
            "UserAttributes": [
                {"Name": "email", "Value": email},
                {"Name": "email_verified", "Value": "true"},
            ],
            "DesiredDeliveryMediums": ["EMAIL"],
        }
        if temporary_password is not None:
            kwargs["TemporaryPassword"] = temporary_password

        try:
            response = self._client.admin_create_user(**kwargs)
        except ClientError as exc:
            raise ExternalServiceError(
                f"Failed to invite Cognito user {username!r}.",
                code="ONECH_COGNITO_INVITE_FAILED",
                doc_path="docs/spec.md",
            ) from exc

        if groups:
            self.set_groups(username, groups)

        return _normalize_user(response.get("User", {"Username": username}))

    def set_groups(self, username: str, groups: Sequence[str]) -> tuple[str, ...]:
        """Reconcile a user's Cognito group memberships to match `groups` exactly."""
        desired = {g.strip() for g in groups if g.strip()}
        try:
            existing_resp = self._client.admin_list_groups_for_user(
                UserPoolId=self._user_pool_id,
                Username=username,
            )
            current = {
                str(group["GroupName"])
                for group in existing_resp.get("Groups", [])
                if "GroupName" in group
            }
            for group_name in sorted(current - desired):
                self._client.admin_remove_user_from_group(
                    UserPoolId=self._user_pool_id,
                    Username=username,
                    GroupName=group_name,
                )
            for group_name in sorted(desired - current):
                self._client.admin_add_user_to_group(
                    UserPoolId=self._user_pool_id,
                    Username=username,
                    GroupName=group_name,
                )
        except ClientError as exc:
            raise ExternalServiceError(
                f"Failed to update Cognito groups for user {username!r}.",
                code="ONECH_COGNITO_GROUPS_FAILED",
                doc_path="docs/spec.md",
            ) from exc

        return tuple(sorted(desired))

    def disable(self, username: str) -> None:
        """Disable a Cognito user account."""
        try:
            self._client.admin_disable_user(
                UserPoolId=self._user_pool_id,
                Username=username,
            )
        except ClientError as exc:
            raise ExternalServiceError(
                f"Failed to disable Cognito user {username!r}.",
                code="ONECH_COGNITO_DISABLE_FAILED",
                doc_path="docs/spec.md",
            ) from exc
