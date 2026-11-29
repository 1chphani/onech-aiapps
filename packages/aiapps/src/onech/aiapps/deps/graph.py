"""Deterministic `onech.deps/1` DAG builder, orphan detector, waivers, and provenance queries."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from datetime import UTC, datetime
from typing import Any, cast

from onech.aiapps.config.models import OnechConfig
from onech.aiapps.deps.catalog import (
    CAPABILITY_CATALOG,
    RECIPES_REQUIRING_DOCAI,
    RECIPES_REQUIRING_JOBS,
    RECIPES_REQUIRING_SAP,
    SECTION_TO_CAPABILITY,
    LeafTemplate,
)
from onech.aiapps.errors import ExitCode, OnechError, PolicyViolationError

__all__ = [
    "PROTECTED_WAIVER_TAGS",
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

PROTECTED_WAIVER_TAGS: frozenset[str] = frozenset({"residency", "security", "hardened"})
_VALID_LEAF_SOURCES: frozenset[str] = frozenset(
    {"interview", "scan", "customer_run_scan", "questionnaire", "assumed_strict", "compose"}
)


def compute_deps_hash(graph: dict[str, Any]) -> str:
    """Compute canonical SHA-256 content hash over a `onech.deps/1` payload (excluding `content_hash`)."""
    canonical = {k: v for k, v in graph.items() if k != "content_hash"}
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return f"sha256:{hashlib.sha256(encoded).hexdigest()}"


def _env_source(environment: dict[str, Any], key: str) -> str:
    source_map = environment.get("_source")
    if isinstance(source_map, dict):
        raw_val = cast(dict[str, Any], source_map).get(key)
        if isinstance(raw_val, str) and raw_val in _VALID_LEAF_SOURCES:
            return raw_val
    method = environment.get("discovery_method")
    if isinstance(method, str) and method in _VALID_LEAF_SOURCES:
        return method
    return "compose"


def _resolve_leaf_state(
    template: LeafTemplate,
    requirements: dict[str, Any],
    environment: dict[str, Any],
) -> tuple[str, str | None, str, bool]:
    """Return `(status, evidence, source, blocking)` for a single leaf template."""
    net = environment.get("network")
    net_map = cast(dict[str, Any], net) if isinstance(net, dict) else {}
    repo = requirements.get("repo")
    repo_map = cast(dict[str, Any], repo) if isinstance(repo, dict) else {}
    integrations = requirements.get("integrations")
    int_map = cast(dict[str, Any], integrations) if isinstance(integrations, dict) else {}
    sap = int_map.get("sap")
    sap_map = cast(dict[str, Any], sap) if isinstance(sap, dict) else {}

    if template.id == "leaf.repo.target":
        url = repo_map.get("url")
        if isinstance(url, str) and url:
            return ("provided", url, "interview", False)
        return ("unknown", None, "compose", True)

    if template.id == "leaf.network.vpc":
        vpc_id = net_map.get("vpc_id")
        if isinstance(vpc_id, str) and vpc_id:
            return ("provided", vpc_id, _env_source(environment, "network.vpc_id"), False)
        return ("unknown", None, "compose", True)

    if template.id == "leaf.network.subnets":
        subnets = net_map.get("private_subnet_ids")
        if isinstance(subnets, list) and subnets:
            joined = ",".join(sorted(str(s) for s in cast(list[Any], subnets)))
            return (
                "provided",
                joined,
                _env_source(environment, "network.private_subnet_ids"),
                False,
            )
        return ("unknown", None, "compose", True)

    if template.id == "leaf.network.egress":
        egress = net_map.get("egress")
        if isinstance(egress, str) and egress:
            return ("provided", egress, _env_source(environment, "network.egress"), False)
        return ("unknown", None, "compose", True)

    if template.id == "leaf.sap.endpoint_secret":
        secret = sap_map.get("base_url_secret")
        if isinstance(secret, str) and secret:
            return ("provided", secret, "interview", False)
        return ("unknown", None, "compose", True)

    if template.id == "leaf.aws.kms_key":
        kms_keys = environment.get("kms_keys")
        if isinstance(kms_keys, list) and kms_keys:
            first_key = sorted(str(k) for k in cast(list[Any], kms_keys))[0]
            return ("provided", first_key, _env_source(environment, "kms_keys"), False)
        return ("unknown", None, "compose", template.default_blocking)

    if template.id == "leaf.aws.bedrock_model_access":
        avail = environment.get("bedrock_models_available")
        if isinstance(avail, list) and avail:
            return (
                "provided",
                f"{len(cast(list[Any], avail))} models available",
                _env_source(environment, "bedrock_models_available"),
                False,
            )
        return ("unknown", None, "compose", template.default_blocking)

    return ("unknown", None, "compose", template.default_blocking)


def build_deps_graph(
    requirements: dict[str, Any],
    environment: dict[str, Any],
    policy: dict[str, Any] | None = None,
    *,
    due_date: str | None = None,
) -> dict[str, Any]:
    """Build a deterministic `onech.deps/1` DAG activating only required capabilities."""
    _ = policy  # reserved for future policy-specific leaves
    apps_raw = requirements.get("apps", [])
    apps: list[dict[str, Any]] = [
        cast(dict[str, Any], a) for a in cast(list[Any], apps_raw) if isinstance(a, dict)
    ]
    integrations = requirements.get("integrations")
    int_map = cast(dict[str, Any], integrations) if isinstance(integrations, dict) else {}

    # 1. Build requirement nodes and map each capability to the requirement IDs that activate it.
    req_nodes: dict[str, dict[str, Any]] = {}
    cap_activators: dict[str, set[str]] = {}

    def _activate(cap_id: str, req_id: str) -> None:
        cap_activators.setdefault(cap_id, set()).add(req_id)

    # Always-on baseline requirements for any Phase 1 app.
    base_req_ids: list[str] = []
    for app in apps:
        recipe = str(app["recipe"])
        req_id = f"req.app.{app['id']}" if app.get("id") else f"req.app.{recipe}"
        base_req_ids.append(req_id)
        req_nodes[req_id] = {
            "id": req_id,
            "kind": "requirement",
            "label": f"App recipe: {recipe}",
            "activated_by": [req_id],
        }
        for core_cap in (
            "core.db",
            "core.api",
            "core.auth",
            "core.storage",
            "core.llm",
            "core.evals",
            "core.repo",
            "core.network",
        ):
            _activate(core_cap, req_id)

        if recipe in RECIPES_REQUIRING_DOCAI:
            _activate("core.docai", req_id)
        if recipe in RECIPES_REQUIRING_JOBS:
            _activate("core.jobs", req_id)
        if recipe in RECIPES_REQUIRING_SAP:
            _activate("core.sap", req_id)
        review = app.get("review")
        if (review is not None and review != "none") or (
            review is None and recipe in RECIPES_REQUIRING_DOCAI
        ):
            _activate("core.hitl", req_id)

    if int_map.get("sap") is not None:
        sap_req_id = "req.integration.sap"
        req_nodes[sap_req_id] = {
            "id": sap_req_id,
            "kind": "requirement",
            "label": "SAP ERP Integration",
            "activated_by": [sap_req_id],
        }
        _activate("core.sap", sap_req_id)

    if int_map.get("idp") is not None:
        idp_req_id = "req.integration.idp"
        req_nodes[idp_req_id] = {
            "id": idp_req_id,
            "kind": "requirement",
            "label": "External Identity Provider",
            "activated_by": [idp_req_id],
        }
        _activate("core.auth", idp_req_id)

    # 2. Emit nodes, edges, and leaves ONLY for activated capabilities.
    nodes_by_id: dict[str, dict[str, Any]] = dict(req_nodes)
    edges_set: set[tuple[str, str, str]] = set()
    leaves_by_id: dict[str, dict[str, Any]] = {}

    hardened = bool(requirements.get("hardened", False))

    for cap_id in sorted(cap_activators.keys()):
        spec = CAPABILITY_CATALOG[cap_id]
        activators = sorted(cap_activators[cap_id])
        nodes_by_id[cap_id] = {
            "id": cap_id,
            "kind": "capability",
            "label": spec.label,
            "activated_by": activators,
        }
        for req_id in activators:
            edges_set.add((req_id, cap_id, "activates"))

        for leaf_tpl in spec.leaves:
            status, evidence, source, blocking = _resolve_leaf_state(
                leaf_tpl, requirements, environment
            )
            tags = set(leaf_tpl.tags)
            if hardened and ("security" in tags or "residency" in tags):
                tags.add("hardened")
            sorted_tags = sorted(tags)

            nodes_by_id[leaf_tpl.id] = {
                "id": leaf_tpl.id,
                "kind": "leaf",
                "label": leaf_tpl.label,
                "activated_by": activators,
            }
            edges_set.add((cap_id, leaf_tpl.id, "requires"))
            leaves_by_id[leaf_tpl.id] = {
                "id": leaf_tpl.id,
                "kind": leaf_tpl.kind,
                "phase": leaf_tpl.phase,
                "owner": leaf_tpl.owner,
                "role": leaf_tpl.role,
                "status": status,
                "evidence": evidence,
                "source": source,
                "blocking": blocking,
                "tags": sorted_tags,
                "due_date": due_date,
                "activated_by": activators,
                "waiver": None,
            }

    sorted_nodes = [nodes_by_id[nid] for nid in sorted(nodes_by_id.keys())]
    sorted_edges = [{"from": src, "to": dst, "kind": kind} for src, dst, kind in sorted(edges_set)]
    sorted_leaves = [leaves_by_id[lid] for lid in sorted(leaves_by_id.keys())]

    graph: dict[str, Any] = {
        "schema": "onech.deps/1",
        "nodes": sorted_nodes,
        "edges": sorted_edges,
        "leaves": sorted_leaves,
    }
    graph["content_hash"] = compute_deps_hash(graph)
    return graph


def find_orphans(
    onech_config: OnechConfig | dict[str, Any],
    deps_graph: dict[str, Any],
) -> list[str]:
    """Return sorted `aiapps.<section>` paths present in `onech.yaml` without an activating capability.

    Honors declared `aiapps.escape_hatches:` entries matching either the section name,
    `aiapps.<section>`, or the corresponding capability ID.
    """
    if isinstance(onech_config, OnechConfig):
        raw_aiapps = onech_config.aiapps.model_dump(exclude_none=True)
    else:
        aiapps_val = onech_config.get("aiapps", {})
        raw_aiapps = cast(dict[str, Any], aiapps_val) if isinstance(aiapps_val, dict) else {}

    activated_caps: set[str] = {
        str(node["id"])
        for node in cast(list[dict[str, Any]], deps_graph.get("nodes", []))
        if node.get("kind") == "capability"
    }

    escape_hatches_raw = raw_aiapps.get("escape_hatches", [])
    escaped_targets: set[str] = set()
    if isinstance(escape_hatches_raw, (list, tuple)):
        for eh in cast(list[Any], escape_hatches_raw):
            if isinstance(eh, dict):
                eh_map = cast(dict[str, Any], eh)
                for field in ("id", "resource_type"):
                    val = eh_map.get(field)
                    if isinstance(val, str) and val:
                        escaped_targets.add(val)

    orphans: list[str] = []
    for section, cap_id in sorted(SECTION_TO_CAPABILITY.items()):
        if raw_aiapps.get(section) is None:
            continue
        if cap_id in activated_caps:
            continue
        qualified = f"aiapps.{section}"
        if section in escaped_targets or qualified in escaped_targets or cap_id in escaped_targets:
            continue
        orphans.append(qualified)

    return orphans


def waive_leaf(
    graph: dict[str, Any],
    leaf_id: str,
    by: str,
    reason: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Waive a non-protected leaf in `deps.json`; refuses `residency`, `security`, or `hardened` tags."""
    if not by.strip() or not reason.strip():
        raise OnechError(
            "Both --by and --reason must be non-empty when waiving a leaf.",
            code="ONECH_WAIVER_INVALID",
            exit_code=ExitCode.USAGE,
            remediation="Provide non-empty --by <name> and --reason <text>.",
        )

    updated = deepcopy(graph)
    leaves = cast(list[dict[str, Any]], updated.get("leaves", []))
    target_leaf: dict[str, Any] | None = None
    for leaf in leaves:
        if leaf.get("id") == leaf_id:
            target_leaf = leaf
            break

    if target_leaf is None:
        raise OnechError(
            f"Leaf {leaf_id!r} not found in deps.json.",
            code="ONECH_LEAF_NOT_FOUND",
            exit_code=ExitCode.NOT_FOUND,
            valid_values=sorted(str(item["id"]) for item in leaves),
            remediation="Run `onech aiapps deps status` to list valid leaf IDs.",
        )

    leaf_tags = set(cast(list[str], target_leaf.get("tags", [])))
    blocked_tags = sorted(PROTECTED_WAIVER_TAGS.intersection(leaf_tags))
    if blocked_tags:
        raise PolicyViolationError(
            f"Cannot waive leaf {leaf_id!r} because it carries protected tag(s): {', '.join(blocked_tags)}.",
            code="ONECH_WAIVER_FORBIDDEN",
            remediation="Resolve this dependency leaf directly; residency, security, and hardened leaves cannot be waived.",
            doc_path="docs/spec.md",
        )

    ts = now if now is not None else datetime.now(UTC)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)
    target_leaf["status"] = "waived"
    target_leaf["blocking"] = False
    target_leaf["waiver"] = {
        "by": by.strip(),
        "reason": reason.strip(),
        "waived_at": ts.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    updated["content_hash"] = compute_deps_hash(updated)
    return updated


def why_leaf(graph: dict[str, Any], leaf_id: str) -> dict[str, Any]:
    """Trace a leaf's provenance backward through capabilities to activating requirement IDs."""
    leaves = cast(list[dict[str, Any]], graph.get("leaves", []))
    target_leaf = next((lf for lf in leaves if lf.get("id") == leaf_id), None)
    if target_leaf is None:
        raise OnechError(
            f"Leaf {leaf_id!r} not found in deps.json.",
            code="ONECH_LEAF_NOT_FOUND",
            exit_code=ExitCode.NOT_FOUND,
            valid_values=sorted(str(item["id"]) for item in leaves),
            remediation="Run `onech aiapps deps status` to list valid leaf IDs.",
        )

    edges = cast(list[dict[str, Any]], graph.get("edges", []))
    parents_of: dict[str, list[str]] = {}
    for edge in edges:
        parents_of.setdefault(str(edge["to"]), []).append(str(edge["from"]))

    capabilities = sorted(set(parents_of.get(leaf_id, [])))
    paths: list[list[str]] = []
    requirements_set: set[str] = set()
    for cap in capabilities:
        reqs = sorted(set(parents_of.get(cap, [])))
        if not reqs:
            paths.append([cap, leaf_id])
        for req in reqs:
            requirements_set.add(req)
            paths.append([req, cap, leaf_id])

    if not requirements_set:
        requirements_set.update(cast(list[str], target_leaf.get("activated_by", [])))

    return {
        "leaf_id": leaf_id,
        "status": target_leaf["status"],
        "phase": target_leaf["phase"],
        "owner": target_leaf["owner"],
        "role": target_leaf["role"],
        "blocking": target_leaf["blocking"],
        "activated_by": sorted(cast(list[str], target_leaf.get("activated_by", []))),
        "capabilities": capabilities,
        "requirements": sorted(requirements_set),
        "paths": sorted(paths),
    }


def deps_status(graph: dict[str, Any]) -> dict[str, Any]:
    """Summarize leaf statuses and blocking counts by phase."""
    leaves = cast(list[dict[str, Any]], graph.get("leaves", []))
    by_status: dict[str, int] = {"unknown": 0, "provided": 0, "verified": 0, "waived": 0}
    by_phase: dict[str, int] = {"pre_generate": 0, "pre_deploy": 0}
    blocking_leaves: list[str] = []

    for leaf in leaves:
        status = str(leaf.get("status", "unknown"))
        phase = str(leaf.get("phase", "pre_deploy"))
        if status in by_status:
            by_status[status] += 1
        if phase in by_phase:
            by_phase[phase] += 1
        if leaf.get("blocking") and status == "unknown":
            blocking_leaves.append(str(leaf["id"]))

    return {
        "schema": graph.get("schema", "onech.deps/1"),
        "content_hash": graph.get("content_hash"),
        "total_nodes": len(cast(list[Any], graph.get("nodes", []))),
        "total_edges": len(cast(list[Any], graph.get("edges", []))),
        "total_leaves": len(leaves),
        "blocking_count": len(blocking_leaves),
        "blocking_leaves": sorted(blocking_leaves),
        "by_status": by_status,
        "by_phase": by_phase,
    }


def deps_next(graph: dict[str, Any]) -> list[dict[str, Any]]:
    """Return unresolved blocking leaves ordered `pre_generate` first, then `pre_deploy`, then by ID."""
    leaves = cast(list[dict[str, Any]], graph.get("leaves", []))
    phase_order = {"pre_generate": 0, "pre_deploy": 1}
    unresolved = [
        leaf for leaf in leaves if leaf.get("blocking") and leaf.get("status") == "unknown"
    ]
    unresolved.sort(key=lambda lf: (phase_order.get(str(lf.get("phase")), 9), str(lf.get("id"))))
    return unresolved


def deps_to_mermaid(graph: dict[str, Any]) -> str:
    """Render deterministic Mermaid `flowchart LR` representation of `deps.json`."""
    lines: list[str] = ["flowchart LR"]
    nodes = cast(list[dict[str, Any]], graph.get("nodes", []))
    edges = cast(list[dict[str, Any]], graph.get("edges", []))
    for node in sorted(nodes, key=lambda n: str(n["id"])):
        nid = str(node["id"]).replace(".", "_")
        label = str(node["label"]).replace('"', "'")
        lines.append(f'  {nid}["{node["id"]}: {label}"]')
    for edge in sorted(edges, key=lambda e: (str(e["from"]), str(e["to"]))):
        src = str(edge["from"]).replace(".", "_")
        dst = str(edge["to"]).replace(".", "_")
        lines.append(f"  {src} --> {dst}")
    return "\n".join(lines) + "\n"


def _leaf_template_lookup() -> dict[str, LeafTemplate]:
    lookup: dict[str, LeafTemplate] = {}
    for spec in CAPABILITY_CATALOG.values():
        for tpl in spec.leaves:
            lookup[tpl.id] = tpl
    return lookup


def build_gaps_report(graph: dict[str, Any]) -> dict[str, Any]:
    """Build `gaps.yaml` payload conforming to `contracts/v1/gaps.schema.json`."""
    templates = _leaf_template_lookup()
    unresolved = deps_next(graph)
    gaps: list[dict[str, Any]] = []
    for leaf in unresolved:
        lid = str(leaf["id"])
        tpl = templates.get(lid)
        reason = tpl.reason if tpl is not None else f"Unresolved blocking leaf: {lid}."
        remediation = (
            tpl.remediation
            if tpl is not None
            else f"Provide required evidence for {lid} and re-run compose."
        )
        gaps.append(
            {
                "leaf_id": lid,
                "kind": leaf["kind"],
                "phase": leaf["phase"],
                "owner": leaf["owner"],
                "role": leaf["role"],
                "reason": reason,
                "remediation": remediation,
                "due_date": leaf.get("due_date"),
            }
        )
    return {
        "schema_version": "1.0",
        "blocking_count": len(gaps),
        "gaps": gaps,
    }
