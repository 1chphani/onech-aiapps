"""Tenant-scoped ontology store, drift verification, and prompt context (`P3-ONTOLOGY`)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from onech.aiapps.errors import ConfigError, ExitCode, OnechError, PolicyViolationError
from onech.aiapps.kpi.metrics import validate_readonly_tenant_sql

__all__ = [
    "OntologyDocument",
    "OntologyMetric",
    "OntologyStore",
    "OntologyTerm",
]


class OntologyTerm(BaseModel):
    """Canonical domain term with optional synonyms and entity binding."""

    model_config = ConfigDict(extra="forbid")

    canonical: str = Field(min_length=1)
    domain: str = Field(min_length=1)
    definition: str = Field(min_length=1)
    synonyms: list[str] = Field(default_factory=list[str])
    entity: str | None = None

    @field_validator("canonical", "domain", "definition")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("must be a non-empty string")
        return cleaned

    @field_validator("synonyms")
    @classmethod
    def _clean_synonyms(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        seen: set[str] = set()
        for item in value:
            norm = item.strip()
            if not norm:
                continue
            key = norm.lower()
            if key not in seen:
                seen.add(key)
                cleaned.append(norm)
        return cleaned

    @field_validator("entity")
    @classmethod
    def _clean_entity(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class OntologyMetric(BaseModel):
    """Named metric backed by read-only `:tenant_id`-bound SQL."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    domain: str = Field(min_length=1)
    description: str = Field(min_length=1)
    sql: str = Field(min_length=1)
    unit: str = Field(default="count", min_length=1)

    @field_validator("name", "domain", "description", "unit")
    @classmethod
    def _strip_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("must be a non-empty string")
        return cleaned

    @field_validator("sql")
    @classmethod
    def _validate_sql(cls, value: str) -> str:
        return validate_readonly_tenant_sql(value)


class OntologyDocument(BaseModel):
    """Validated ontology document containing domain terms and tenant-safe metrics."""

    model_config = ConfigDict(extra="forbid")

    version: str = Field(default="1.0", min_length=1)
    namespace: str = Field(min_length=1)
    terms: list[OntologyTerm] = Field(default_factory=list[OntologyTerm])
    metrics: list[OntologyMetric] = Field(default_factory=list[OntologyMetric])

    @field_validator("version", "namespace")
    @classmethod
    def _strip_meta(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("must be a non-empty string")
        return cleaned


def _compute_schema_hash(document: OntologyDocument) -> str:
    """Compute a deterministic `sha256:<hex>` digest for an `OntologyDocument`."""
    payload = document.model_dump(mode="json")
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return f"sha256:{hashlib.sha256(encoded).hexdigest()}"


def _normalize_hash(lock_hash: str) -> str:
    cleaned = lock_hash.strip().lower()
    if not cleaned:
        return ""
    if cleaned.startswith("sha256:"):
        return cleaned
    return f"sha256:{cleaned}"


class OntologyStore:
    """In-memory validated ontology store with drift detection and tenant ACL filters."""

    def __init__(self, document: OntologyDocument, *, schema_hash: str | None = None) -> None:
        self._document = document
        self._schema_hash = schema_hash or _compute_schema_hash(document)
        self._canonical_index: dict[str, OntologyTerm] = {}
        self._synonym_index: dict[str, OntologyTerm] = {}
        self._metric_index: dict[str, OntologyMetric] = {}

        for term in document.terms:
            self._canonical_index[term.canonical.lower()] = term
            for syn in term.synonyms:
                self._synonym_index.setdefault(syn.lower(), term)

        for metric in document.metrics:
            self._metric_index[metric.name.lower()] = metric

    @property
    def document(self) -> OntologyDocument:
        """Return the validated `OntologyDocument`."""
        return self._document

    @property
    def schema_hash(self) -> str:
        """Return the deterministic `sha256:<hex>` digest of the ontology."""
        return self._schema_hash

    @classmethod
    def load(cls, path_or_dict: str | Path | Mapping[str, Any]) -> OntologyStore:
        """Load and validate an ontology from a YAML/JSON file path or Python mapping."""
        raw: Any
        if isinstance(path_or_dict, Mapping):
            raw = dict(path_or_dict)
        else:
            path = Path(path_or_dict)
            if not path.is_file():
                raise ConfigError(
                    f"Ontology file not found: {path}",
                    code="ONECH_ONTOLOGY_NOT_FOUND",
                    exit_code=ExitCode.NOT_FOUND,
                    remediation="Provide a valid path to an ontology YAML or JSON file.",
                )
            text = path.read_text(encoding="utf-8")
            try:
                raw = json.loads(text) if path.suffix.lower() == ".json" else yaml.safe_load(text)
            except (json.JSONDecodeError, yaml.YAMLError) as exc:
                raise ConfigError(
                    f"Failed to parse ontology file {path}: {exc}",
                    code="ONECH_ONTOLOGY_PARSE_ERROR",
                    remediation="Fix YAML/JSON syntax errors in the ontology definition.",
                ) from exc

        if not isinstance(raw, Mapping):
            raise ConfigError(
                "Ontology root must be a mapping/object.",
                code="ONECH_ONTOLOGY_INVALID",
                remediation="Define namespace, terms, and metrics as a top-level mapping.",
            )

        try:
            document = OntologyDocument.model_validate(raw)
        except PolicyViolationError:
            raise
        except ValidationError as exc:
            raise ConfigError(
                f"Ontology validation failed: {exc}",
                code="ONECH_ONTOLOGY_INVALID",
                remediation="Fix invalid or unknown fields in the ontology document.",
            ) from exc

        return cls(document, schema_hash=_compute_schema_hash(document))

    def verify_drift(self, expected_lock_hash: str) -> str:
        """Verify ontology digest against `expected_lock_hash`; raise `PolicyViolationError` on drift."""
        expected = _normalize_hash(expected_lock_hash)
        if not expected or expected != self._schema_hash:
            raise PolicyViolationError(
                f"Ontology schema drift detected: expected {expected or '<empty>'}, "
                f"computed {self._schema_hash}.",
                code="ONECH_ONTOLOGY_DRIFT_DETECTED",
                exit_code=ExitCode.POLICY_CONFLICT,
                remediation="Regenerate the ontology lock hash or revert unintended ontology changes.",
                doc_path="docs/spec.md",
            )
        return self._schema_hash

    def resolve_term(self, query: str) -> OntologyTerm | None:
        """Resolve a term case-insensitively by canonical name first, then synonym."""
        key = query.strip().lower()
        if not key:
            return None
        if key in self._canonical_index:
            return self._canonical_index[key]
        return self._synonym_index.get(key)

    def metric(self, name: str) -> OntologyMetric:
        """Return a named metric after confirming its SQL passes read-only tenant validation."""
        key = name.strip().lower()
        found = self._metric_index.get(key)
        if found is None:
            raise OnechError(
                f"Ontology metric {name!r} not found in namespace {self._document.namespace!r}.",
                code="ONECH_ONTOLOGY_METRIC_NOT_FOUND",
                exit_code=ExitCode.NOT_FOUND,
                valid_values=sorted(m.name for m in self._document.metrics),
                remediation="Request a metric declared in the ontology document.",
            )
        validate_readonly_tenant_sql(found.sql)
        return found

    def kb_filter(
        self,
        tenant_id: str,
        *,
        domain: str | None = None,
        entity: str | None = None,
    ) -> dict[str, Any]:
        """Build a mandatory tenant-scoped ACL filter for Knowledge Base retrieval."""
        cleaned_tenant = tenant_id.strip()
        if not cleaned_tenant:
            raise PolicyViolationError(
                "Ontology KB filter requires a non-empty tenant_id.",
                code="ONECH_ONTOLOGY_TENANT_REQUIRED",
                exit_code=ExitCode.POLICY_CONFLICT,
                remediation="Pass the authenticated principal's tenant_id to kb_filter().",
            )
        acl_filter: dict[str, Any] = {"tenant_id": cleaned_tenant}
        if domain is not None and domain.strip():
            acl_filter["domain"] = domain.strip()
        if entity is not None and entity.strip():
            acl_filter["entity"] = entity.strip()
        return acl_filter

    def context_for(self, domain: str, *, max_terms: int = 20) -> dict[str, Any]:
        """Return a deterministic prompt-ready context dictionary for `domain`."""
        cleaned_domain = domain.strip()
        if not cleaned_domain:
            raise ConfigError(
                "domain must be a non-empty string.",
                code="ONECH_ONTOLOGY_DOMAIN_INVALID",
                remediation="Provide a domain name when building ontology prompt context.",
            )
        if max_terms < 1:
            raise ConfigError(
                f"max_terms must be >= 1; got {max_terms}.",
                code="ONECH_ONTOLOGY_MAX_TERMS_INVALID",
                remediation="Pass max_terms >= 1.",
            )

        target = cleaned_domain.lower()
        matching_terms = sorted(
            (t for t in self._document.terms if t.domain.lower() == target),
            key=lambda t: t.canonical.lower(),
        )
        matching_metrics = sorted(
            (m for m in self._document.metrics if m.domain.lower() == target),
            key=lambda m: m.name.lower(),
        )

        selected_terms = matching_terms[:max_terms]
        return {
            "namespace": self._document.namespace,
            "version": self._document.version,
            "domain": cleaned_domain,
            "schema_hash": self._schema_hash,
            "terms": [
                {
                    "canonical": t.canonical,
                    "definition": t.definition,
                    "synonyms": list(t.synonyms),
                    "entity": t.entity,
                }
                for t in selected_terms
            ],
            "metrics": [
                {
                    "name": m.name,
                    "description": m.description,
                    "unit": m.unit,
                }
                for m in matching_metrics
            ],
            "truncated": len(matching_terms) > max_terms,
        }
