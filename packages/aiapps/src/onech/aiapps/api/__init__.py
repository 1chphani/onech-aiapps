"""API Gateway REST runtime primitives (`onech.aiapps.api`, node `M3-API`)."""

from __future__ import annotations

from onech.aiapps.api.pagination import (
    DEFAULT_PAGE_LIMIT,
    MAX_PAGE_LIMIT,
    Page,
    paginate,
)
from onech.aiapps.api.problem import (
    PROBLEM_CONTENT_TYPE,
    problem_body,
    problem_from_error,
    problem_response,
)
from onech.aiapps.api.resolver import (
    OnechApiApp,
    app,
    current_request_id,
    current_user,
    require_role,
)

__all__ = [
    "DEFAULT_PAGE_LIMIT",
    "MAX_PAGE_LIMIT",
    "PROBLEM_CONTENT_TYPE",
    "OnechApiApp",
    "Page",
    "app",
    "current_request_id",
    "current_user",
    "paginate",
    "problem_body",
    "problem_from_error",
    "problem_response",
    "require_role",
]
