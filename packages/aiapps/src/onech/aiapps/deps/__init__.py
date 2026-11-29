"""Requirement-driven capability catalog, dependency DAG builder, orphan check, and waivers."""

from __future__ import annotations

from onech.aiapps.deps.catalog import (
    CAPABILITY_CATALOG,
    RECIPES_REQUIRING_DOCAI,
    RECIPES_REQUIRING_JOBS,
    RECIPES_REQUIRING_KNOWLEDGE,
    RECIPES_REQUIRING_SAP,
    SECTION_TO_CAPABILITY,
    CapabilitySpec,
    LeafTemplate,
)
from onech.aiapps.deps.graph import (
    PROTECTED_WAIVER_TAGS,
    build_deps_graph,
    build_gaps_report,
    compute_deps_hash,
    deps_next,
    deps_status,
    deps_to_mermaid,
    find_orphans,
    waive_leaf,
    why_leaf,
)

__all__ = [
    "CAPABILITY_CATALOG",
    "PROTECTED_WAIVER_TAGS",
    "RECIPES_REQUIRING_DOCAI",
    "RECIPES_REQUIRING_JOBS",
    "RECIPES_REQUIRING_KNOWLEDGE",
    "RECIPES_REQUIRING_SAP",
    "SECTION_TO_CAPABILITY",
    "CapabilitySpec",
    "LeafTemplate",
    "build_deps_graph",
    "build_gaps_report",
    "compute_deps_hash",
    "deps_next",
    "deps_status",
    "deps_to_mermaid",
    "find_orphans",
    "waive_leaf",
    "why_leaf",
]
