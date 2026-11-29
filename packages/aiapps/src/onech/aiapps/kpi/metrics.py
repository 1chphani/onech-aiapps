"""Read-only tenant-scoped KPI registry and CloudWatch EMF metric emission (`M12-KPI`)."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Mapping
from typing import Any, Protocol, cast, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from onech.aiapps.errors import ConfigError, ExitCode, OnechError, PolicyViolationError

__all__ = [
    "KpiDefinition",
    "KpiExecutor",
    "KpiQueryResult",
    "KpiRegistry",
    "emf_metric",
    "emf_metric_json",
    "validate_readonly_tenant_sql",
]

_START_READONLY_RE = re.compile(r"^\s*(?:SELECT|WITH)\b", re.IGNORECASE)
_TENANT_BIND_RE = re.compile(r"(?<!:):tenant_id\b")
_DOLLAR_TAG_RE = re.compile(r"\$[A-Za-z_0-9]*\$")
_FORBIDDEN_SQL_RE = re.compile(
    r"\b(?:INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|CREATE|GRANT|REVOKE|"
    r"MERGE|CALL|COPY|EXECUTE|EXEC|SET|VACUUM|ANALYZE|REPLACE|LOCK|INTO)\b",
    re.IGNORECASE,
)


def _scan_sql_code_only(sql: str) -> str:
    """Single-pass SQL scanner stripping comments and masking string/dollar-quoted literals.

    Prevents comment-delimiter interleaving inside string literals (e.g. `'/*' ... '*/'`).
    """
    out: list[str] = []
    n = len(sql)
    i = 0
    while i < n:
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < n else ""

        # Line comment: -- ... \n
        if ch == "-" and nxt == "-":
            i += 2
            while i < n and sql[i] != "\n":
                i += 1
            out.append(" ")
            continue

        # Block comment (supports PostgreSQL nested /* /* ... */ */)
        if ch == "/" and nxt == "*":
            depth = 1
            i += 2
            while i < n and depth > 0:
                if i + 1 < n and sql[i] == "/" and sql[i + 1] == "*":
                    depth += 1
                    i += 2
                elif i + 1 < n and sql[i] == "*" and sql[i + 1] == "/":
                    depth -= 1
                    i += 2
                else:
                    i += 1
            if depth > 0:
                raise PolicyViolationError(
                    "KPI SQL contains an unterminated block comment.",
                    code="ONECH_KPI_SQL_MALFORMED",
                    remediation="Close all /* ... */ block comments.",
                    doc_path="docs/spec.md",
                )
            out.append(" ")
            continue

        # Single-quoted string literal (handles '' escapes)
        if ch == "'":
            i += 1
            closed = False
            while i < n:
                if sql[i] == "'":
                    if i + 1 < n and sql[i + 1] == "'":
                        i += 2
                        continue
                    i += 1
                    closed = True
                    break
                i += 1
            if not closed:
                raise PolicyViolationError(
                    "KPI SQL contains an unterminated string literal.",
                    code="ONECH_KPI_SQL_MALFORMED",
                    remediation="Close all single-quoted string literals.",
                    doc_path="docs/spec.md",
                )
            out.append("''")
            continue

        # PostgreSQL dollar-quoted literal ($tag$...$tag$)
        if ch == "$":
            m = _DOLLAR_TAG_RE.match(sql, i)
            if m is not None:
                tag = m.group(0)
                end_idx = sql.find(tag, m.end())
                if end_idx == -1:
                    raise PolicyViolationError(
                        "KPI SQL contains an unterminated dollar-quoted literal.",
                        code="ONECH_KPI_SQL_MALFORMED",
                        remediation="Close all PostgreSQL dollar-quoted literals.",
                        doc_path="docs/spec.md",
                    )
                i = end_idx + len(tag)
                out.append("''")
                continue

        out.append(ch)
        i += 1

    return "".join(out).strip()


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class KpiDefinition(_StrictModel):
    """Registered read-only tenant-scoped KPI SQL query."""

    name: str = Field(min_length=1)
    sql: str = Field(min_length=1)
    unit: str = Field(default="count", min_length=1)


class KpiQueryResult(_StrictModel):
    """Result of executing a registered KPI query for a specific tenant."""

    name: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    unit: str = Field(min_length=1)
    rows: list[dict[str, Any]] = Field(default_factory=list[dict[str, Any]])
    value: float | None = None


@runtime_checkable
class KpiExecutor(Protocol):
    """Callable protocol for executing read-only parameterized SQL queries."""

    def __call__(self, sql: str, params: Mapping[str, Any]) -> Any: ...


def validate_readonly_tenant_sql(sql: str) -> str:
    """Validate that `sql` is a single read-only `SELECT`/`WITH` query bound to `:tenant_id`.

    Raises `PolicyViolationError` (exit code 10) if the query attempts mutations,
    multiple statements, or omits `:tenant_id`.
    """
    if not sql or not sql.strip():
        raise PolicyViolationError(
            "KPI SQL query must not be empty.",
            code="ONECH_KPI_SQL_EMPTY",
            remediation="Provide a read-only SELECT or WITH query containing :tenant_id.",
            doc_path="docs/spec.md",
        )

    scrubbed_code = _scan_sql_code_only(sql)
    without_trailing_semicolon = (
        scrubbed_code[:-1].strip() if scrubbed_code.endswith(";") else scrubbed_code
    )

    if ";" in without_trailing_semicolon:
        raise PolicyViolationError(
            "KPI SQL must be a single read-only statement; multiple statements are forbidden.",
            code="ONECH_KPI_SQL_MULTI_STATEMENT",
            remediation="Remove extra statements separated by ';'.",
            doc_path="docs/spec.md",
        )

    if not _START_READONLY_RE.match(without_trailing_semicolon):
        raise PolicyViolationError(
            "KPI SQL must begin with SELECT or WITH.",
            code="ONECH_KPI_SQL_NOT_READONLY",
            valid_values=["SELECT", "WITH"],
            remediation="Rewrite the KPI query as a read-only SELECT or WITH CTE.",
            doc_path="docs/spec.md",
        )

    forbidden = _FORBIDDEN_SQL_RE.search(without_trailing_semicolon)
    if forbidden is not None:
        raise PolicyViolationError(
            f"KPI SQL contains forbidden non-read-only keyword {forbidden.group(0).upper()!r}.",
            code="ONECH_KPI_SQL_MUTATION_FORBIDDEN",
            remediation="Remove all DML/DDL/session-mutating keywords from KPI SQL.",
            doc_path="docs/spec.md",
        )

    if _TENANT_BIND_RE.search(without_trailing_semicolon) is None:
        raise PolicyViolationError(
            "KPI SQL must bind `:tenant_id` to enforce strict tenant isolation.",
            code="ONECH_KPI_SQL_MISSING_TENANT_BIND",
            remediation="Filter the KPI query using `tenant_id = :tenant_id`.",
            doc_path="docs/spec.md",
        )

    return sql.strip()


def _normalize_rows(raw: Any) -> tuple[list[dict[str, Any]], float | None]:
    if raw is None:
        return [], None
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        val = float(raw)
        return [{"value": val}], val
    if isinstance(raw, Mapping):
        raw_map = cast(Mapping[str, Any], raw)
        row: dict[str, Any] = {str(k): v for k, v in raw_map.items()}
        val = _extract_scalar(row)
        return [row], val
    if isinstance(raw, list):
        raw_list = cast(list[Any], raw)
        rows: list[dict[str, Any]] = []
        for item in raw_list:
            if isinstance(item, Mapping):
                item_map = cast(Mapping[str, Any], item)
                rows.append({str(k): v for k, v in item_map.items()})
            else:
                rows.append({"value": item})
        val = _extract_scalar(rows[0]) if len(rows) == 1 else None
        return rows, val
    return [{"value": raw}], None


def _extract_scalar(row: Mapping[str, Any]) -> float | None:
    if len(row) == 1:
        only_val = next(iter(row.values()))
        if isinstance(only_val, (int, float)) and not isinstance(only_val, bool):
            return float(only_val)
    if (
        "value" in row
        and isinstance(row["value"], (int, float))
        and not isinstance(row["value"], bool)
    ):
        return float(row["value"])
    return None


class KpiRegistry:
    """In-memory registry of validated, read-only, tenant-scoped KPI SQL definitions."""

    def __init__(self) -> None:
        self._metrics: dict[str, KpiDefinition] = {}

    def register(self, name: str, sql: str, unit: str = "count") -> KpiDefinition:
        """Register a read-only KPI query after enforcing `SELECT`/`WITH` and `:tenant_id`."""
        cleaned_name = name.strip()
        if not cleaned_name:
            raise ConfigError(
                "KPI metric name must not be empty.",
                code="ONECH_KPI_NAME_INVALID",
                remediation="Provide a non-empty metric name.",
            )
        cleaned_unit = unit.strip()
        if not cleaned_unit:
            raise ConfigError(
                "KPI metric unit must not be empty.",
                code="ONECH_KPI_UNIT_INVALID",
                remediation="Provide a non-empty metric unit (e.g. 'count', 'Percent', 'Milliseconds').",
            )
        validated_sql = validate_readonly_tenant_sql(sql)
        definition = KpiDefinition(name=cleaned_name, sql=validated_sql, unit=cleaned_unit)
        self._metrics[cleaned_name] = definition
        return definition

    def get(self, name: str) -> KpiDefinition:
        """Return a registered `KpiDefinition` or raise `OnechError(NOT_FOUND)`."""
        definition = self._metrics.get(name)
        if definition is None:
            raise OnechError(
                f"KPI metric {name!r} is not registered.",
                code="ONECH_KPI_NOT_FOUND",
                exit_code=ExitCode.NOT_FOUND,
                valid_values=sorted(self._metrics.keys()),
                remediation=f"Register {name!r} with KpiRegistry.register() before querying.",
            )
        return definition

    def list_metrics(self) -> list[KpiDefinition]:
        """List all registered KPI definitions sorted by name."""
        return [self._metrics[k] for k in sorted(self._metrics.keys())]

    def query(
        self,
        name: str,
        tenant_id: str,
        executor: KpiExecutor,
        *,
        params: Mapping[str, Any] | None = None,
    ) -> KpiQueryResult:
        """Execute a registered KPI query with mandatory `:tenant_id` parameter binding."""
        cleaned_tenant = tenant_id.strip()
        if not cleaned_tenant:
            raise PolicyViolationError(
                "KPI query requires a non-empty tenant_id.",
                code="ONECH_KPI_TENANT_REQUIRED",
                remediation="Pass an explicit non-empty tenant_id to KpiRegistry.query().",
            )
        definition = self.get(name)
        bound_params: dict[str, Any] = dict(params) if params is not None else {}
        bound_params["tenant_id"] = cleaned_tenant
        raw_result = executor(definition.sql, bound_params)
        rows, scalar_value = _normalize_rows(raw_result)
        return KpiQueryResult(
            name=definition.name,
            tenant_id=cleaned_tenant,
            unit=definition.unit,
            rows=rows,
            value=scalar_value,
        )


def emf_metric(
    namespace: str,
    name: str,
    value: int | float,
    tenant_id: str,
    unit: str = "Count",
    *,
    dimensions: Mapping[str, str] | None = None,
    timestamp_ms: int | None = None,
) -> dict[str, Any]:
    """Emit a CloudWatch Embedded Metric Format (EMF) JSON dictionary tagged with `TenantId`."""
    if not namespace.strip() or not name.strip() or not tenant_id.strip():
        raise ConfigError(
            "EMF metric requires non-empty namespace, name, and tenant_id.",
            code="ONECH_KPI_EMF_INVALID",
            remediation="Provide non-empty namespace, name, and tenant_id values.",
        )
    if isinstance(value, bool):
        raise ConfigError(
            "EMF metric value must be numeric (int or float), not bool.",
            code="ONECH_KPI_EMF_VALUE_INVALID",
        )

    ts = timestamp_ms if timestamp_ms is not None else int(time.time() * 1000)
    dim_values: dict[str, str] = {"TenantId": tenant_id.strip()}
    if dimensions:
        for k, v in dimensions.items():
            if k != "TenantId":
                dim_values[str(k)] = str(v)

    dim_keys = list(dim_values.keys())
    payload: dict[str, Any] = {
        "_aws": {
            "Timestamp": ts,
            "CloudWatchMetrics": [
                {
                    "Namespace": namespace.strip(),
                    "Dimensions": [dim_keys],
                    "Metrics": [{"Name": name.strip(), "Unit": unit.strip() or "Count"}],
                }
            ],
        },
        **dim_values,
        name.strip(): float(value) if isinstance(value, float) else int(value),
    }
    return payload


def emf_metric_json(
    namespace: str,
    name: str,
    value: int | float,
    tenant_id: str,
    unit: str = "Count",
    *,
    dimensions: Mapping[str, str] | None = None,
    timestamp_ms: int | None = None,
) -> str:
    """Serialize a CloudWatch EMF metric dictionary to a single-line JSON log string."""
    return json.dumps(
        emf_metric(
            namespace,
            name,
            value,
            tenant_id,
            unit=unit,
            dimensions=dimensions,
            timestamp_ms=timestamp_ms,
        ),
        sort_keys=True,
        separators=(",", ":"),
    )
