#!/usr/bin/env python3
"""Validate docs/dependency-map.json DAG acyclicity and hard-dependency ordering."""

from __future__ import annotations

import json
import sys
from collections import deque
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAP_PATH = ROOT / "docs" / "dependency-map.json"


def validate_dependency_map(path: Path = MAP_PATH) -> list[str]:
    errors: list[str] = []
    data = json.loads(path.read_text(encoding="utf-8"))

    valid_statuses = set(data.get("rules", {}).get("status_enum", []))
    valid_dep_types = set(data.get("rules", {}).get("dep_types", []))
    nodes = data.get("nodes", [])

    by_id: dict[str, dict[str, object]] = {}
    for node in nodes:
        node_id = node.get("id")
        if not isinstance(node_id, str) or not node_id:
            errors.append(f"Node missing valid string id: {node!r}")
            continue
        if node_id in by_id:
            errors.append(f"Duplicate node id: {node_id}")
        by_id[node_id] = node

        status = node.get("status")
        if valid_statuses and status not in valid_statuses:
            errors.append(
                f"Node {node_id}: invalid status {status!r} (allowed: {sorted(valid_statuses)})"
            )
        if status == "done" and not node.get("evidence_ref"):
            errors.append(f"Node {node_id} is 'done' but missing non-empty evidence_ref")

    indegree: dict[str, int] = {nid: 0 for nid in by_id}
    adj: dict[str, list[str]] = {nid: [] for nid in by_id}

    for node_id, node in by_id.items():
        deps = node.get("depends_on", [])
        if not isinstance(deps, list):
            errors.append(f"Node {node_id}: depends_on must be a list")
            continue
        for dep in deps:
            dep_id = dep.get("id") if isinstance(dep, dict) else None
            dep_type = dep.get("type") if isinstance(dep, dict) else None
            if not isinstance(dep_id, str) or dep_id not in by_id:
                errors.append(f"Node {node_id}: dangling dependency {dep_id!r}")
                continue
            if valid_dep_types and dep_type not in valid_dep_types:
                errors.append(f"Node {node_id}: invalid dep type {dep_type!r} on {dep_id}")
            adj[dep_id].append(node_id)
            indegree[node_id] += 1

            node_status = node.get("status")
            if node_status in {"done", "in_progress"} and dep_type == "hard":
                dep_status = by_id[dep_id].get("status")
                if dep_status != "done":
                    errors.append(
                        f"Node {node_id} is {node_status!r} but hard dependency {dep_id} is {dep_status!r}"
                    )

    queue: deque[str] = deque(nid for nid, deg in indegree.items() if deg == 0)
    visited = 0
    while queue:
        cur = queue.popleft()
        visited += 1
        for nxt in adj[cur]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append(nxt)

    if visited != len(by_id):
        cycle_nodes = sorted(nid for nid, deg in indegree.items() if deg > 0)
        errors.append(f"Cycle detected in dependency-map.json involving: {', '.join(cycle_nodes)}")

    return errors


def main() -> int:
    errors = validate_dependency_map()
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    data = json.loads(MAP_PATH.read_text(encoding="utf-8"))
    print(f"✓ Dependency DAG valid ({len(data['nodes'])} nodes, acyclic, hard deps ordered).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
