"""Bounded graph queries and source-hash verified code evidence reads."""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

from documa.codegraph.document_adapter import block_body, read_local_document
from documa.codegraph.models import CodeEdgeType, CodeNodeKind, EdgeResolution, sha256_bytes, sha256_text
from documa.codegraph.search import EntryIndex, rank_entries
from documa.codegraph.store import CodeGraphError, _freshness, _metadata, graph_coverage, graph_receipt_index_digest, open_code_graph
from documa.codegraph.tour import tour_entries, tour_steps
from documa.core.errors import DocumaError
from documa.core.evidence import EvidenceReceipt, canonical_index_digest, make_evidence_receipt


QUERY_INTENTS = {
    "lookup",
    "explore",
    "dependencies",
    "callers",
    "callees",
    "trace",
    "impact",
    "cycles",
    "overview",
    "diff",
    "git_diff",
    "tour",
}
HARD_RESOLUTIONS = {EdgeResolution.EXACT.value, EdgeResolution.RESOLVED.value}
CALL_EDGE_TYPES = {
    CodeEdgeType.CALLS.value,
    CodeEdgeType.CONSTRUCTS.value,
    CodeEdgeType.REGISTERS_CALLBACK.value,
    CodeEdgeType.BINDS.value,
}
DEPENDENCY_EDGE_TYPES = {CodeEdgeType.IMPORTS_MODULE.value, CodeEdgeType.IMPORTS_SYMBOL.value, CodeEdgeType.DEPENDS_ON_CRATE.value}
IMPACT_EDGE_TYPES = CALL_EDGE_TYPES | DEPENDENCY_EDGE_TYPES | {
    CodeEdgeType.INHERITS.value,
    CodeEdgeType.IMPLEMENTS.value,
    CodeEdgeType.EXPORTS.value,
    CodeEdgeType.DOCUMENTS.value,
    CodeEdgeType.TESTS.value,
}
TRACE_EDGE_TYPES = IMPACT_EDGE_TYPES | {CodeEdgeType.DECORATES.value}


class TokenCounter(Protocol):
    name: str

    def count(self, text: str) -> int: ...


def _json(value: str | None) -> dict[str, Any]:
    return json.loads(value) if value else {}


def _span(row: sqlite3.Row, prefix: str = "") -> dict[str, int] | None:
    start = row[f"{prefix}start_line"]
    end = row[f"{prefix}end_line"]
    if start is None or end is None:
        return None
    result = {"startLine": int(start), "endLine": int(end)}
    if row[f"{prefix}start_column"] is not None:
        result["startColumn"] = int(row[f"{prefix}start_column"])
    if row[f"{prefix}end_column"] is not None:
        result["endColumn"] = int(row[f"{prefix}end_column"])
    return result


def _node_payload(row: sqlite3.Row, metric: sqlite3.Row | None = None) -> dict[str, Any]:
    payload = {
        "nodeId": str(row["node_id"]),
        "kind": str(row["kind"]),
        "qualifiedName": str(row["qualified_name"]),
        "displayName": str(row["display_name"]),
        "sourceLocator": row["source_locator"],
        "contentHash": row["content_hash"],
        "summary": row["summary"],
        **({"signature": row["signature"]} if row["signature"] else {}),
        **({"role": row["role"]} if row["role"] else {}),
        **({"sourceSpan": value} if (value := _span(row)) else {}),
        "metadata": _json(row["metadata_json"]),
    }
    if metric is not None:
        payload["metrics"] = {
            "fanIn": int(metric["fan_in"]),
            "fanOut": int(metric["fan_out"]),
            "afferentCoupling": int(metric["afferent_coupling"]),
            "efferentCoupling": int(metric["efferent_coupling"]),
            "instability": float(metric["instability"]),
            **({"cycleId": metric["cycle_id"], "cycleSize": int(metric["cycle_size"])} if metric["cycle_id"] else {}),
        }
    return payload


def _edge_payload(row: sqlite3.Row) -> dict[str, Any]:
    span = _span(row)
    return {
        "edgeId": str(row["edge_id"]),
        "sourceNodeId": str(row["source_node_id"]),
        "targetNodeId": str(row["target_node_id"]),
        "type": str(row["type"]),
        "resolution": str(row["resolution"]),
        "resolver": str(row["resolver"]),
        **({"confidence": float(row["confidence"])} if row["confidence"] is not None else {}),
        "evidence": {
            **({"occurrenceId": row["occurrence_id"]} if row["occurrence_id"] else {}),
            **({"fileId": row["file_id"]} if row["file_id"] else {}),
            **({"sourceSpan": span} if span else {}),
            **({"sourceHash": row["evidence_hash"]} if row["evidence_hash"] else {}),
        },
        "metadata": _json(row["metadata_json"]),
    }


def _find_nodes(connection: sqlite3.Connection, selectors: list[str], query: str | None = None) -> list[str]:
    found: list[str] = []
    for selector in selectors:
        rows = connection.execute(
            """
            SELECT node_id FROM nodes
            WHERE node_id = ? OR qualified_name = ? OR display_name = ?
            ORDER BY CASE WHEN node_id = ? THEN 0 WHEN qualified_name = ? THEN 1 ELSE 2 END, qualified_name
            LIMIT 12
            """,
            (selector, selector, selector, selector, selector),
        )
        found.extend(str(row["node_id"]) for row in rows)
    if query and not found:
        terms = [term.casefold() for term in re.findall(r"[\w.:-]+", query, flags=re.UNICODE) if len(term) > 1]
        if terms:
            clauses = " OR ".join("lower(qualified_name) LIKE ? OR lower(display_name) LIKE ? OR lower(summary) LIKE ?" for _ in terms)
            values: list[str] = []
            for term in terms:
                pattern = f"%{term}%"
                values.extend([pattern, pattern, pattern])
            rows = connection.execute(
                f"SELECT node_id FROM nodes WHERE {clauses} ORDER BY kind, qualified_name LIMIT 12",
                values,
            )
            found.extend(str(row["node_id"]) for row in rows)
    output: list[str] = []
    seen: set[str] = set()
    for node_id in found:
        if node_id not in seen:
            seen.add(node_id)
            output.append(node_id)
    return output


def _traverse(
    connection: sqlite3.Connection,
    seeds: list[str],
    edge_types: set[str],
    include_possible: bool,
    *,
    direction: str,
    max_hops: int,
    max_nodes: int,
    allowed_ids: set[str] | None,
    tour: bool,
    targets: set[str] | None = None,
) -> tuple[list[str], dict[str, list[str]], dict[str, sqlite3.Row]]:
    # FIFO discovery order is also the first dequeue order. Mark on enqueue
    # so duplicates and high fan-out cannot grow the queue past max_nodes.
    ordered = list(dict.fromkeys(seeds))[:max_nodes]
    paths: dict[str, list[str]] = {seed: [] for seed in ordered}
    by_edge_id: dict[str, sqlite3.Row] = {}
    if not max_hops or len(ordered) == max_nodes:
        return ordered, paths, by_edge_id

    columns = []
    if direction in {"outgoing", "both"}:
        columns.append("source_node_id")
    if direction in {"incoming", "both"}:
        columns.append("target_node_id")
    # Separate the two index seeks to avoid a scan on type/resolution.
    seeks = " UNION ALL ".join(f"SELECT * FROM edges WHERE {column}=?" for column in columns)
    order = "CASE WHEN type = 'tests' THEN 0 ELSE 1 END,type,edge_id"
    if tour:
        order = "coalesce(start_line,0),coalesce(start_column,0),edge_id"
    sql = f"SELECT * FROM ({seeks}) ORDER BY {order}"
    resolutions = HARD_RESOLUTIONS | ({EdgeResolution.POSSIBLE.value} if include_possible else set())
    for node_id in ordered:
        path = paths[node_id]
        if len(path) >= max_hops:
            break
        if targets and node_id in targets:
            continue
        for edge in connection.execute(sql, [node_id] * len(columns)):
            if edge["type"] not in edge_types or edge["resolution"] not in resolutions:
                continue
            source, target = edge["source_node_id"], edge["target_node_id"]
            neighbor = target if source == node_id else source
            if neighbor in paths or (allowed_ids is not None and neighbor not in allowed_ids):
                continue
            edge_id = edge["edge_id"]
            by_edge_id[edge_id] = edge
            paths[neighbor] = [*path, edge_id]
            ordered.append(neighbor)
            if len(ordered) == max_nodes:
                return ordered, paths, by_edge_id
    return ordered, paths, by_edge_id


def _metric_map(connection: sqlite3.Connection, node_ids: list[str]) -> dict[str, sqlite3.Row]:
    if not node_ids:
        return {}
    placeholders = ",".join("?" for _ in node_ids)
    return {
        str(row["node_id"]): row
        for row in connection.execute(f"SELECT * FROM metrics WHERE node_id IN ({placeholders})", node_ids)
    }


def _is_public_api(node: dict[str, Any]) -> bool:
    if node["kind"] not in {CodeNodeKind.FUNCTION.value, CodeNodeKind.METHOD.value, CodeNodeKind.CLASS.value}:
        return False
    decorators = [str(value).casefold() for value in node.get("metadata", {}).get("decorators", [])]
    route_markers = (".get", ".post", ".put", ".patch", ".delete", ".route", "endpoint", "command")
    return not node["displayName"].startswith("_") and (not decorators or any(marker in value for value in decorators for marker in route_markers))


class CodeGraphSnapshot:
    """Short-lived read transaction for many questions about one verified generation.

    Check workspace contents at entry only. A subsequent sync does not change
    this reader. Context evidence still checks the current generation and bytes.
    Use a context manager and close promptly to release the SQLite WAL reader.
    """

    def __init__(self, workspace_id: str, store_dir: str | Path = ".documa"):
        self._workspace_id = workspace_id
        self._store = Path(store_dir).resolve()
        self._connection: sqlite3.Connection | None = None
        self._index: EntryIndex | None = None
        self._coverage: dict[str, dict[str, int]] = {}

    def __enter__(self) -> CodeGraphSnapshot:
        if self._connection is not None:
            raise RuntimeError("Code graph snapshot already open.")
        connection = open_code_graph(self._workspace_id, self._store)
        try:
            if _freshness(connection, _metadata(connection))["state"] != "fresh":
                raise CodeGraphError("CODE_GRAPH_STALE", "Synchronize the workspace before opening a snapshot.")
            self._coverage = graph_coverage(connection)
            self._index = EntryIndex(connection)
            self._connection = connection
        except BaseException:
            connection.close()
            raise
        return self

    def __exit__(self, *exc: object) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None
            self._index = None

    def query(self, query: str, *, symbols: list[str] | None = None, max_nodes: int = 12,
              max_hops: int = 2, include_possible: bool = False, max_evidence_blocks: int = 3) -> dict[str, Any]:
        """Explore the pinned graph, even if the working tree has since changed."""
        return query_code_graph(
            self._workspace_id, intent="explore", query=query, symbols=symbols, max_nodes=max_nodes,
            max_hops=max_hops, include_possible=include_possible, max_evidence_blocks=max_evidence_blocks,
            store_dir=self._store, _snapshot=self,
        )

    def context(self, query: str, *, token_counter: TokenCounter, symbols: list[str] | None = None,
                max_response_tokens: int = 2000) -> dict[str, Any]:
        """Explore the pinned graph and revalidate returned evidence against live sources."""
        return code_context(
            self._workspace_id, query, intent="explore", symbols=symbols, store_dir=self._store,
            token_counter=token_counter, max_response_tokens=max_response_tokens, _snapshot=self,
        )


def query_code_graph(
    workspace_id: str,
    *,
    query: str | None = None,
    intent: str = "lookup",
    symbols: list[str] | None = None,
    targets: list[str] | None = None,
    max_hops: int = 2,
    max_nodes: int = 12,
    max_evidence_blocks: int = 3,
    include_possible: bool = False,
    expected_generation: str | None = None,
    max_navigation_tokens: int | None = None,
    max_navigation_bytes: int | None = None,
    token_counter: TokenCounter | None = None,
    store_dir: str | Path = ".documa",
    base_ref: str = "HEAD",
    head_ref: str = "worktree",
    _scoped_paths: set[str] | None = None,
    _git_path_prefixes: tuple[str, ...] = (),
    _snapshot: CodeGraphSnapshot | None = None,
) -> dict[str, Any]:
    """Return a bounded proof-carrying repository graph slice."""

    if intent not in QUERY_INTENTS:
        raise CodeGraphError("CODE_GRAPH_INTENT_INVALID", f"Unknown code graph intent: {intent}")
    if max_hops < 0 or max_hops > 5 or max_nodes < 1 or max_nodes > 100 or not 1 <= max_evidence_blocks <= 3:
        raise CodeGraphError("CODE_GRAPH_LIMIT_INVALID", "Code graph query limits are outside the supported range.")
    if max_navigation_tokens is not None and token_counter is None:
        raise CodeGraphError("TOKEN_COUNTER_UNAVAILABLE", "A real token counter is required for a token hard cap.")
    if intent == "git_diff":
        from documa.codegraph.git_review import git_diff_context

        return git_diff_context(workspace_id, base_ref=base_ref, head_ref=head_ref, expected_generation=expected_generation,
                                max_nodes=max_nodes, max_hops=max_hops, store_dir=store_dir, path_prefixes=_git_path_prefixes)
    if _snapshot is None:
        connection = open_code_graph(workspace_id, store_dir)
    else:
        if _snapshot._connection is None or _snapshot._index is None:
            raise RuntimeError("Use CodeGraphSnapshot inside a with block.")
        if _snapshot._workspace_id != workspace_id or intent != "explore":
            raise ValueError("Snapshot workspace or intent mismatch.")
        connection = _snapshot._connection
    try:
        metadata = _metadata(connection)
        generation = metadata.get("active_generation")
        if expected_generation is not None and expected_generation != generation:
            raise CodeGraphError("CODE_GRAPH_STALE", "Code graph generation changed before query.")
        if intent in {"explore", "tour"}:
            freshness = _freshness(connection, metadata) if _snapshot is None else {"state": "snapshot"}
            if _snapshot is None and freshness["state"] != "fresh":
                return {
                    "status": "error", "code": "CODE_GRAPH_STALE", "workspaceId": workspace_id,
                    "generation": generation, "freshness": freshness,
                    "nextAction": {"tool": "documa_sync_code_graph", "arguments": {"root": metadata["workspace_root"], **{
                        key: value for key, value in _json(metadata.get("scope")).items() if key != "adapters"
                    }, "store_dir": str(store_dir)}},
                }
        selector_values = list(dict.fromkeys(symbols or []))
        if intent in {"explore", "tour"}:
            seed_ids = _find_nodes(connection, selector_values)
            if not seed_ids:
                if intent == "tour" and not query and not selector_values:
                    seed_ids = tour_entries(connection, min(max_nodes, 3))
                elif _snapshot is not None:
                    seed_ids = _snapshot._index.rank(query or "", limit=min(max_nodes, 3), scoped_paths=_scoped_paths)
                else:
                    seed_ids = rank_entries(
                        connection, query or "", limit=1 if intent == "tour" else min(max_nodes, 3),
                        scoped_paths=_scoped_paths,
                    )
        else:
            seed_ids = _find_nodes(connection, selector_values, query)
        target_ids = _find_nodes(connection, list(dict.fromkeys(targets or [])))
        allowed_ids = None
        if _scoped_paths is not None:
            allowed_ids = {
                row["node_id"] for row in connection.execute("SELECT node_id,source_locator FROM nodes")
                if row["source_locator"] in _scoped_paths
            }
            seed_ids = [node_id for node_id in seed_ids if node_id in allowed_ids]
            target_ids = [node_id for node_id in target_ids if node_id in allowed_ids]
        if intent == "trace" and (not seed_ids or not target_ids):
            raise CodeGraphError("CODE_GRAPH_TRACE_ENDPOINTS_REQUIRED", "Trace requires resolvable source and target symbols.")

        paths: dict[str, list[str]] = {}
        edge_rows: dict[str, sqlite3.Row] = {}
        change_payload: list[dict[str, Any]] = []
        if intent == "diff":
            changes = list(connection.execute("SELECT * FROM changes ORDER BY entity_type,change_type,entity_id"))
            change_payload = [
                {
                    "changeType": str(row["change_type"]),
                    "entityType": str(row["entity_type"]),
                    "entityId": str(row["entity_id"]),
                    **({"before": json.loads(row["before_json"])} if row["before_json"] else {}),
                    **({"after": json.loads(row["after_json"])} if row["after_json"] else {}),
                }
                for row in changes[:max_nodes]
            ]
            selected_ids = [
                str(row["entity_id"])
                for row in changes
                if row["entity_type"] == "node" and row["change_type"] != "removed"
            ][:max_nodes]
        elif intent == "cycles":
            rows = connection.execute(
                "SELECT node_id FROM metrics WHERE cycle_id IS NOT NULL ORDER BY cycle_id,node_id LIMIT ?",
                (max_nodes,),
            )
            selected_ids = [str(row["node_id"]) for row in rows]
        elif intent == "overview":
            rows = connection.execute(
                "SELECT node_id FROM metrics ORDER BY cycle_size DESC, (fan_in+fan_out) DESC, node_id LIMIT ?",
                (max_nodes,),
            )
            selected_ids = [str(row["node_id"]) for row in rows]
        else:
            if not seed_ids:
                selected_ids = []
            else:
                if intent == "dependencies":
                    edge_types, direction = DEPENDENCY_EDGE_TYPES, "outgoing"
                elif intent == "callers":
                    edge_types, direction = CALL_EDGE_TYPES, "incoming"
                elif intent == "callees":
                    edge_types, direction = CALL_EDGE_TYPES, "outgoing"
                elif intent == "impact":
                    edge_types, direction = IMPACT_EDGE_TYPES, "incoming"
                elif intent == "trace":
                    edge_types, direction = TRACE_EDGE_TYPES, "outgoing"
                elif intent == "explore":
                    edge_types, direction = TRACE_EDGE_TYPES, "both"
                elif intent == "tour":
                    edge_types, direction = TRACE_EDGE_TYPES, "outgoing"
                else:
                    edge_types, direction = TRACE_EDGE_TYPES | {CodeEdgeType.CONTAINS.value}, "outgoing"
                selected_ids, paths, edge_rows = _traverse(
                    connection, seed_ids, edge_types, include_possible,
                    allowed_ids=allowed_ids, tour=intent == "tour",
                    direction=direction,
                    max_hops=0 if intent == "lookup" else max_hops,
                    max_nodes=max_nodes,
                    targets=set(target_ids) if intent == "trace" else None,
                )
        if allowed_ids is not None:
            selected_ids = [node_id for node_id in selected_ids if node_id in allowed_ids]
        if selected_ids:
            placeholders = ",".join("?" for _ in selected_ids)
            rows_by_id = {
                str(row["node_id"]): row
                for row in connection.execute(f"SELECT * FROM nodes WHERE node_id IN ({placeholders})", selected_ids)
            }
        else:
            rows_by_id = {}
        metrics = _metric_map(connection, selected_ids)
        nodes = [_node_payload(rows_by_id[node_id], metrics.get(node_id)) for node_id in selected_ids if node_id in rows_by_id]
        enrichment_provider = metadata.get("summary_enrichment_provider")
        enrichment_version = metadata.get("summary_enrichment_version")
        if enrichment_provider and enrichment_version:
            for node in nodes:
                enriched = connection.execute(
                    """
                    SELECT summary FROM enrichments
                    WHERE node_id=? AND provider=? AND provider_version=? AND source_hash=?
                    """,
                    (
                        node["nodeId"],
                        enrichment_provider,
                        enrichment_version,
                        node.get("contentHash"),
                    ),
                ).fetchone()
                if enriched:
                    node["enrichedSummary"] = str(enriched["summary"])
                    node["summaryEnrichment"] = {
                        "provider": enrichment_provider,
                        "version": enrichment_version,
                        "authoritative": False,
                    }
        used_edge_ids = list(dict.fromkeys(edge_id for node_id in selected_ids for edge_id in paths.get(node_id, [])))
        edges = [_edge_payload(edge_rows[value]) for value in used_edge_ids if value in edge_rows]
        proof_paths = [
            {"nodeId": node_id, "edgeIds": paths[node_id]}
            for node_id in selected_ids
            if paths.get(node_id)
        ]
        readable = [
            node["nodeId"]
            for node in nodes
            if node.get("sourceLocator")
            and not (node["kind"] == CodeNodeKind.FILE.value and node["metadata"].get("language") == "document")
            and node["kind"] in {
                CodeNodeKind.METHOD.value,
                CodeNodeKind.FUNCTION.value,
                CodeNodeKind.CLASS.value,
                CodeNodeKind.FILE.value,
                CodeNodeKind.MODULE.value,
                CodeNodeKind.DOCUMENT_BLOCK.value,
                CodeNodeKind.CRATE.value,
                CodeNodeKind.RUST_MODULE.value,
            }
        ]
        if intent == "explore" and readable:
            callsites = [
                str(edge["evidence"]["occurrenceId"]) for edge in edges
                if edge["type"] in CALL_EDGE_TYPES and edge["evidence"].get("occurrenceId")
                and readable[0] in {edge["sourceNodeId"], edge["targetNodeId"]}
            ]
            binding = next((
                edge for edge in edges if edge["type"] == CodeEdgeType.BINDS.value
                and readable[0] in {edge["sourceNodeId"], edge["targetNodeId"]}
            ), None)
            if binding:
                readable = [binding["targetNodeId"], binding["evidence"]["occurrenceId"], binding["metadata"]["registrationId"], *readable]
            else:
                readable = [readable[0], *callsites[:1], *readable[1:]]
            readable = list(dict.fromkeys(readable))
        readable = readable[:max_evidence_blocks]
        file_ids = [str(rows_by_id[node_id]["file_id"]) for node_id in selected_ids if node_id in rows_by_id and rows_by_id[node_id]["file_id"]]
        if file_ids:
            placeholders = ",".join("?" for _ in set(file_ids))
            blindspots = list(
                connection.execute(
                    f"SELECT * FROM blindspots WHERE file_id IN ({placeholders}) ORDER BY source_locator,start_line,code LIMIT 50",
                    sorted(set(file_ids)),
                )
            )
        else:
            blindspots = []
        uncertainty = {
            "count": len(blindspots),
            "items": [
                {
                    "code": str(row["code"]),
                    "sourceLocator": str(row["source_locator"]),
                    "expression": str(row["expression"]),
                    **({"sourceSpan": value} if (value := _span(row)) else {}),
                    "metadata": _json(row["metadata_json"]),
                }
                for row in blindspots
            ],
        }
        result: dict[str, Any] = {
            "workspaceId": workspace_id,
            "generation": generation,
            "previousGeneration": metadata.get("previous_generation") or None,
            "sourceTreeHash": metadata.get("source_tree_hash"),
            "graphFreshness": "verified" if _snapshot is None else "snapshot",
            **({"freshness": freshness, "coverage": graph_coverage(connection) if _snapshot is None else {
                key: values.copy() for key, values in _snapshot._coverage.items()
            }} if intent in {"explore", "tour"} else {}),
            "intent": intent,
            "includePossible": include_possible,
            "nodes": nodes,
            "edges": edges,
            "proofPaths": proof_paths,
            "uncertaintyReceipt": uncertainty,
            **({"changes": change_payload} if intent == "diff" else {}),
            **(
                {
                    "impactReceipt": {
                        "affectedPublicApis": [node["nodeId"] for node in nodes if _is_public_api(node)],
                        "candidateTests": [node["nodeId"] for node in nodes if node.get("role") == "test"],
                        "candidateTestEvidence": [
                            {"nodeId": node["nodeId"], "reason": "static_dependency_path", "edgeIds": paths[node["nodeId"]]}
                            for node in nodes if node.get("role") == "test" and paths.get(node["nodeId"])
                        ],
                        "hardPathCount": sum(
                            1 for edge in edges if edge["resolution"] in HARD_RESOLUTIONS
                        ),
                        "possiblePathCount": sum(
                            1 for edge in edges if edge["resolution"] == EdgeResolution.POSSIBLE.value
                        ),
                    }
                }
                if intent == "impact"
                else {}
            ),
            "recommendedNext": [
                {
                    "tool": "documa_read_code_evidence",
                    "arguments": {
                        "workspace_id": workspace_id,
                        "block_ids": readable,
                        "expected_generation": generation,
                    },
                }
            ]
            if readable
            else [],
        }
        if intent == "tour":
            digests = {}
            if file_ids:
                placeholders = ",".join("?" for _ in set(file_ids))
                digests = dict(connection.execute(
                    f"SELECT relative_path,digest FROM files WHERE file_id IN ({placeholders})", sorted(set(file_ids))
                ))
            result["tour"] = tour_steps(result, digests)
        if max_navigation_tokens is None and max_navigation_bytes is None:
            return result
        serialized = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
        if max_navigation_tokens is not None and token_counter and token_counter.count(serialized) > max_navigation_tokens:
            raise CodeGraphError("CODE_GRAPH_NAVIGATION_BUDGET_EXCEEDED", "Code graph navigation exceeds the token budget.")
        if max_navigation_bytes is not None and len(serialized.encode("utf-8")) > max_navigation_bytes:
            raise CodeGraphError("CODE_GRAPH_NAVIGATION_BUDGET_EXCEEDED", "Code graph navigation exceeds the byte budget.")
        return result
    finally:
        if _snapshot is None:
            connection.close()


def _code_evidence_receipt(
    block: dict[str, Any],
    workspace_id: str,
    index_digest: str,
    metadata: dict[str, str],
    *,
    observed_source_digest: str | None,
    unavailable_reason: str | None = None,
    evidence_changed: bool = False,
) -> EvidenceReceipt:
    historical = block.get("evidenceKind") == "git" or str(block.get("blockId", "")).startswith("scip:")
    span = block.get("sourceSpan") or {}
    locator = {
        "kind": "git_lines" if historical else "worktree",
        "path": block["sourceLocator"],
        **({"commit": block["revision"]} if historical else {}),
        **(
            {"start_line": span["startLine"], "end_line": span["endLine"]}
            if span
            else {}
        ),
        **({"page": block["page"]} if "page" in block else {}),
    }
    schema_version = metadata["schema_version"]
    if historical:
        # A historical blob has its own stable manifest, even when the active
        # worktree index is rebuilt or the file no longer exists in the worktree.
        index_digest = canonical_index_digest(
            "codegraph_git",
            schema_version,
            {block["sourceLocator"]: block["sourceHash"]},
            scope={"commit": block["revision"]},
            configuration={"evidence_format": 1},
        )
    updated = metadata.get("updated_at")
    return make_evidence_receipt(
        source_kind="codegraph",
        source_id=workspace_id,
        evidence_id=block["blockId"],
        locator=locator,
        source_digest=block["sourceHash"],
        observed_source_digest=observed_source_digest,
        content_digest=block.get("contentHash"),
        index_digest=index_digest,
        schema_version=schema_version,
        generated_at=datetime.fromtimestamp(float(updated), timezone.utc).isoformat()
        if updated and not historical
        else None,
        unavailable_reason=unavailable_reason,
        evidence_changed=evidence_changed,
    )


def _fit_code_receipt_budget(
    result: dict[str, Any],
    requested: list[str],
    *,
    max_bytes: int | None,
    max_tokens: int | None,
    token_counter: TokenCounter | None,
) -> dict[str, Any]:
    while True:
        payload = json.dumps(
            {"status": "ok", **result}, ensure_ascii=False, separators=(",", ":")
        )
        bytes_fit = max_bytes is None or len(payload.encode("utf-8")) <= max_bytes
        tokens_fit = max_tokens is None or token_counter.count(payload) <= max_tokens
        if bytes_fit and tokens_fit:
            return result
        if not result["blocks"]:
            raise CodeGraphError(
                "CODE_GRAPH_EVIDENCE_BUDGET_TOO_SMALL",
                "The evidence response metadata exceeds the requested budget.",
            )
        removed = result["blocks"].pop()
        unread = {*result["unreadBlockIds"], removed["blockId"]}
        result["unreadBlockIds"] = [
            block_id for block_id in requested if block_id in unread
        ]
        result["totalBytes"] -= removed["bytes"]
        if token_counter:
            result["totalTokens"] -= removed["tokens"]


def read_code_evidence(
    workspace_id: str,
    block_ids: list[str],
    *,
    expected_generation: str | None = None,
    total_max_tokens: int | None = None,
    total_max_bytes: int | None = None,
    token_counter: TokenCounter | None = None,
    store_dir: str | Path = ".documa",
    max_block_lines: int | None = None,
    include_evidence_receipt: bool = False,
) -> dict[str, Any]:
    """Read one to three source blocks and fail closed on any hash drift."""

    requested = list(dict.fromkeys(block_ids))
    if not requested or len(requested) > 3:
        raise CodeGraphError(
            "CODE_GRAPH_BLOCK_LIMIT", "Read one to three code evidence blocks."
        )
    if max_block_lines is not None and max_block_lines < 1:
        raise CodeGraphError(
            "CODE_GRAPH_LIMIT_INVALID", "Evidence line limit must be positive."
        )
    if total_max_tokens is not None and token_counter is None:
        raise CodeGraphError(
            "TOKEN_COUNTER_UNAVAILABLE",
            "A real token counter is required for a token hard cap.",
        )
    connection = open_code_graph(workspace_id, store_dir)
    try:
        metadata = _metadata(connection)
        generation = metadata.get("active_generation")
        if expected_generation is not None and expected_generation != generation:
            raise CodeGraphError(
                "CODE_GRAPH_STALE",
                "Code graph generation changed before evidence read.",
            )
        root = Path(metadata["workspace_root"]).resolve()
        index_digest = None
        if include_evidence_receipt:
            index_digest = metadata.get("receipt_index_digest")
            if not index_digest:
                indexed_sources = dict(
                    connection.execute("SELECT relative_path, digest FROM files")
                )
                index_digest = graph_receipt_index_digest(
                    _json(metadata["scope"]),
                    indexed_sources,
                    metadata["schema_version"],
                    metadata.get("analyzer_version"),
                )
        placeholders = ",".join("?" for _ in requested)
        rows = list(
            connection.execute(
                f"SELECT * FROM nodes WHERE node_id IN ({placeholders})", requested
            )
        )
        by_id = {str(row["node_id"]): row for row in rows}
        historical = {
            block_id for block_id in requested if block_id.startswith(("git-proof:", "scip:"))
        }
        missing = [
            block_id
            for block_id in requested
            if block_id not in by_id and block_id not in historical
        ]
        if missing:
            placeholders = ",".join("?" for _ in missing)
            sites = connection.execute(
                f"""
                SELECT o.occurrence_id AS node_id, o.file_id, o.text AS qualified_name, 'callsite' AS kind,
                       f.relative_path AS source_locator, o.start_line, o.end_line, o.start_column, o.end_column,
                       o.metadata_json, o.role AS occurrence_role
                FROM occurrences o JOIN files f ON f.file_id = o.file_id
                WHERE o.role IN ('call','callback','import','rust_call','rust_export','cargo_dependency')
                  AND o.occurrence_id IN ({placeholders})
            """,
                missing,
            )
            by_id.update({str(row["node_id"]): row for row in sites})
            missing = [block_id for block_id in missing if block_id not in by_id]
        if missing:
            raise CodeGraphError(
                "CODE_GRAPH_BLOCK_NOT_FOUND",
                f"Unknown code graph blocks: {', '.join(missing)}",
            )
        evidence: list[dict[str, Any]] = []
        unread: list[str] = []
        spent_bytes = 0
        spent_tokens = 0
        for block_id in requested:
            if block_id in historical:
                from documa.codegraph.git_review import read_historical_evidence

                if "scope" not in metadata:
                    raise CodeGraphError(
                        "CODE_GRAPH_STALE",
                        "Synchronize the repository scope before reading Git evidence.",
                    )
                if block_id.startswith("scip:"):
                    from documa.codegraph.scip_store import read_scip_evidence

                    block = read_scip_evidence(connection, root, _json(metadata["scope"]), block_id)
                else:
                    block = read_historical_evidence(root, _json(metadata["scope"]), block_id)
                if index_digest:
                    block["evidence_receipt"] = _code_evidence_receipt(
                        block,
                        workspace_id,
                        index_digest,
                        metadata,
                        observed_source_digest=block["sourceHash"],
                    )
                size = len(block["body"].encode("utf-8"))
                tokens = token_counter.count(block["body"]) if token_counter else 0
                if (
                    total_max_bytes is not None and spent_bytes + size > total_max_bytes
                ) or (
                    total_max_tokens is not None
                    and spent_tokens + tokens > total_max_tokens
                ):
                    unread.append(block_id)
                else:
                    evidence.append(
                        {
                            **block,
                            "bytes": size,
                            **({"tokens": tokens} if token_counter else {}),
                        }
                    )
                    spent_bytes += size
                    spent_tokens += tokens
                continue
            row = by_id[block_id]
            locator = row["source_locator"]
            indexed_metadata = _json(row["metadata_json"])
            if (
                not locator
                or row["kind"]
                in {
                    CodeNodeKind.WORKSPACE.value,
                    CodeNodeKind.PACKAGE.value,
                    CodeNodeKind.EXTERNAL_MODULE.value,
                    CodeNodeKind.EXTERNAL_SYMBOL.value,
                }
                or (
                    row["kind"] == CodeNodeKind.FILE.value
                    and indexed_metadata.get("language") == "document"
                )
            ):
                raise CodeGraphError(
                    "CODE_GRAPH_BLOCK_UNREADABLE",
                    f"Code graph node has no readable source: {block_id}",
                )
            source = (root / str(locator)).resolve()
            in_scope = root in source.parents
            file_row = connection.execute(
                "SELECT digest FROM files WHERE file_id = ?", (row["file_id"],)
            ).fetchone()
            failure_block = (
                {
                    "blockId": block_id,
                    "sourceLocator": str(locator),
                    "sourceSpan": _span(row),
                    "sourceHash": file_row["digest"] if file_row else None,
                    "contentHash": row["content_hash"]
                    if "content_hash" in row.keys()
                    else None,
                }
                if index_digest
                else {}
            )
            if not in_scope or not source.is_file():
                receipt = (
                    _code_evidence_receipt(
                        failure_block,
                        workspace_id,
                        index_digest,
                        metadata,
                        observed_source_digest=None,
                        unavailable_reason="source_missing"
                        if in_scope
                        else "source_forbidden",
                    )
                    if index_digest
                    else None
                )
                raise CodeGraphError(
                    "CODE_GRAPH_SOURCE_INVALID",
                    f"Code evidence source is missing or escapes the workspace: {locator}",
                    receipt=receipt,
                )
            try:
                raw = source.read_bytes()
            except (FileNotFoundError, PermissionError) as exc:
                if not index_digest:
                    raise
                receipt = _code_evidence_receipt(
                    failure_block,
                    workspace_id,
                    index_digest,
                    metadata,
                    observed_source_digest=None,
                    unavailable_reason="source_missing"
                    if isinstance(exc, FileNotFoundError)
                    else "source_forbidden",
                )
                raise CodeGraphError(
                    "CODE_GRAPH_SOURCE_INVALID",
                    f"Code evidence source is unavailable: {locator}",
                    receipt=receipt,
                ) from exc
            observed_digest = sha256_bytes(raw)
            if file_row is None or observed_digest != file_row["digest"]:
                receipt = (
                    _code_evidence_receipt(
                        failure_block,
                        workspace_id,
                        index_digest,
                        metadata,
                        observed_source_digest=observed_digest,
                        unavailable_reason="snapshot_unavailable"
                        if file_row is None
                        else None,
                    )
                    if index_digest
                    else None
                )
                raise CodeGraphError(
                    "CODE_GRAPH_SOURCE_STALE",
                    f"Code source changed after indexing: {locator}",
                    receipt=receipt,
                )
            callsite = row["kind"] == "callsite"
            document_block = row["kind"] == CodeNodeKind.DOCUMENT_BLOCK.value
            span = _span(row)
            if document_block and span is None:
                try:
                    document = read_local_document(source)
                except (DocumaError, ValueError, OSError) as exc:
                    raise CodeGraphError(
                        "CODE_GRAPH_BLOCK_UNREADABLE",
                        f"Could not reread indexed document: {locator}",
                    ) from exc
                body = next(
                    (
                        block_body(block)
                        for page in document.pages
                        if page.page_number == indexed_metadata["page"]
                        for block in page.blocks
                        if block.id == indexed_metadata["blockId"]
                    ),
                    "",
                )
                latest_digest = sha256_bytes(source.read_bytes())
                if latest_digest != file_row["digest"]:
                    receipt = (
                        _code_evidence_receipt(
                            failure_block,
                            workspace_id,
                            index_digest,
                            metadata,
                            observed_source_digest=latest_digest,
                        )
                        if index_digest
                        else None
                    )
                    raise CodeGraphError(
                        "CODE_GRAPH_SOURCE_STALE",
                        f"Document changed while reading evidence: {locator}",
                        receipt=receipt,
                    )
                actual_hash = sha256_text(body)
            elif row["kind"] in {CodeNodeKind.FILE.value, CodeNodeKind.MODULE.value}:
                body = raw.decode("utf-8")
                actual_hash = sha256_bytes(raw)
            else:
                lines = raw.decode("utf-8").splitlines()
                body = "\n".join(
                    lines[int(row["start_line"]) - 1 : int(row["end_line"])]
                )
                actual_hash = sha256_text(body)
            mismatch = (
                indexed_metadata.get("sourceDigest") != file_row["digest"]
                if callsite
                else actual_hash != row["content_hash"]
            )
            if mismatch:
                receipt = (
                    _code_evidence_receipt(
                        failure_block,
                        workspace_id,
                        index_digest,
                        metadata,
                        observed_source_digest=observed_digest,
                        evidence_changed=True,
                    )
                    if index_digest
                    else None
                )
                label = "Callsite source" if callsite else "Code evidence body"
                raise CodeGraphError(
                    "CODE_GRAPH_BODY_HASH_MISMATCH",
                    f"{label} hash mismatch: {block_id}",
                    receipt=receipt,
                )
            if callsite:
                span = {"startLine": span["startLine"], "endLine": span["endLine"]}
            complete = True
            if max_block_lines is not None:
                body_lines = body.splitlines()
                if len(body_lines) > max_block_lines:
                    body = "\n".join(body_lines[:max_block_lines])
                    if span:
                        span = {
                            "startLine": span["startLine"],
                            "endLine": span["startLine"] + max_block_lines - 1,
                        }
                    actual_hash = sha256_text(body)
                    complete = False
            body_bytes = len(body.encode("utf-8"))
            body_tokens = token_counter.count(body) if token_counter else None
            exceeds = (
                total_max_bytes is not None
                and spent_bytes + body_bytes > total_max_bytes
            ) or (
                total_max_tokens is not None
                and spent_tokens + int(body_tokens or 0) > total_max_tokens
            )
            if exceeds:
                unread.append(block_id)
                continue
            evidence_block = {
                "blockId": block_id,
                "title": str(row["qualified_name"]),
                "body": body,
                "sourceLocator": str(locator),
                "sourceSpan": span,
                "sourceFreshness": "fresh",
                "authority": "tool" if document_block else "developer",
                "contentHash": actual_hash,
                **(
                    {"sourceHash": file_row["digest"], "revision": generation}
                    if callsite or document_block or max_block_lines
                    else {}
                ),
                **(
                    {
                        "evidenceKind": {
                            "import": "import",
                            "rust_export": "registration",
                            "cargo_dependency": "dependency",
                        }.get(row["occurrence_role"], "callsite")
                    }
                    if callsite
                    else {}
                ),
                **(
                    {
                        "evidenceKind": "document",
                        "documentBlockId": indexed_metadata["blockId"],
                        "page": indexed_metadata["page"],
                    }
                    if document_block
                    else {}
                ),
                **({"completeBlock": False} if not complete else {}),
                "bytes": body_bytes,
                **({"tokens": body_tokens} if body_tokens is not None else {}),
            }
            if index_digest:
                evidence_block["evidence_receipt"] = _code_evidence_receipt(
                    {**evidence_block, "sourceHash": file_row["digest"]},
                    workspace_id,
                    index_digest,
                    metadata,
                    observed_source_digest=observed_digest,
                )
            evidence.append(evidence_block)
            spent_bytes += body_bytes
            spent_tokens += int(body_tokens or 0)
        result = {
            "workspaceId": workspace_id,
            "generation": generation,
            "sourceTreeHash": metadata.get("source_tree_hash"),
            "blocks": evidence,
            "totalBytes": spent_bytes,
            **({"totalTokens": spent_tokens} if token_counter else {}),
            "unreadBlockIds": unread,
        }
        if include_evidence_receipt:
            return _fit_code_receipt_budget(
                result,
                requested,
                max_bytes=total_max_bytes,
                max_tokens=total_max_tokens,
                token_counter=token_counter,
            )
        return result
    finally:
        connection.close()


def _drop_explore_node(result: dict[str, Any]) -> None:
    removed = result["nodes"].pop()["nodeId"]
    edges = [edge for edge in result["edges"] if removed not in {edge["sourceNodeId"], edge["targetNodeId"]}]
    available_edges = {edge["edgeId"] for edge in edges}
    result["edges"] = edges
    result["proofPaths"] = [path for path in result["proofPaths"] if set(path["edgeIds"]) <= available_edges]


def _fit_explore_response(result: dict[str, Any], limit: int, counter: TokenCounter, store_dir: str | Path) -> dict[str, Any]:
    nodes = result["nodes"]
    summary_keys = {"nodeId", "kind", "qualifiedName", "sourceLocator", "sourceSpan", "contentHash"}
    result["nodes"] = [{key: value for key, value in node.items() if key in summary_keys} for node in nodes]
    edge_keys = {"edgeId", "sourceNodeId", "targetNodeId", "type", "resolution", "evidence"}
    result["edges"] = [
        {key: value for key, value in edge.items() if key in edge_keys or (key == "metadata" and edge["type"] == "binds")}
        for edge in result["edges"]
    ]
    result["uncertaintyReceipt"]["items"] = result["uncertaintyReceipt"]["items"][:3]
    evidence = result["evidence"]
    for field in ("workspaceId", "generation", "sourceTreeHash"):
        evidence.pop(field, None)
    blocks = evidence["blocks"]
    omitted = evidence["unreadBlockIds"]
    limited = len(result["uncertaintyReceipt"]["items"]) != result["uncertaintyReceipt"]["count"]
    receipt = {"tokenizer": counter.name, "limit": limit, "used": 0, "truncated": False}
    result["budgetReceipt"] = receipt

    while True:
        next_blocks = list(dict.fromkeys([*omitted, *(block["blockId"] for block in blocks if not block.get("completeBlock", True))]))
        result.pop("nextAction", None)
        if next_blocks:
            result["nextAction"] = {"tool": "documa_read_code_evidence", "arguments": {
                "workspace_id": result["workspaceId"], "block_ids": next_blocks[:3],
                "expected_generation": result["generation"], "store_dir": str(store_dir),
            }}
        evidence["totalBytes"] = sum(block["bytes"] for block in blocks)
        evidence["totalTokens"] = sum(block.get("tokens", 0) for block in blocks)
        receipt["truncated"] = limited or bool(next_blocks)
        receipt["used"] = 0
        for _ in range(4):
            count = counter.count(json.dumps({"status": "ok", **result}, ensure_ascii=False, separators=(",", ":")))
            if count == receipt["used"]:
                if count <= limit:
                    return result
                break
            receipt["used"] = count

        limited = True
        if len(result["nodes"]) > 3:
            _drop_explore_node(result)
        elif result["uncertaintyReceipt"]["items"]:
            result["uncertaintyReceipt"]["items"].pop()
        elif len(result["edges"]) > 1:
            sites = {block["blockId"] for block in blocks if block.get("evidenceKind") in {"callsite", "import", "registration"}}
            removable = [edge for edge in result["edges"] if edge["evidence"].get("occurrenceId") not in sites]
            edge = (removable or result["edges"])[-1]
            result["edges"].remove(edge)
            result["proofPaths"] = [path for path in result["proofPaths"] if edge["edgeId"] not in path["edgeIds"]]
        elif blocks:
            omitted.insert(0, blocks.pop()["blockId"])
        elif len(result["nodes"]) > 1:
            _drop_explore_node(result)
        else:
            raise CodeGraphError("CODE_GRAPH_RESPONSE_BUDGET_EXCEEDED", "Response budget is too small for verified code context.")


def code_context(
    workspace_id: str,
    query: str,
    *,
    intent: str = "lookup",
    symbols: list[str] | None = None,
    targets: list[str] | None = None,
    max_hops: int = 2,
    include_possible: bool = False,
    expected_generation: str | None = None,
    total_max_tokens: int | None = None,
    total_max_bytes: int | None = None,
    max_response_tokens: int | None = None,
    max_nodes: int = 12,
    max_evidence_blocks: int = 3,
    max_navigation_tokens: int | None = None,
    max_navigation_bytes: int | None = None,
    token_counter: TokenCounter | None = None,
    store_dir: str | Path = ".documa",
    base_ref: str = "HEAD",
    head_ref: str = "worktree",
    view: str = "legacy",
    scope_paths: list[str] | None = None,
    anchor_from_diff: bool = False,
    cursor: str | None = None,
    _snapshot: CodeGraphSnapshot | None = None,
) -> dict[str, Any]:
    """One-call agent workflow: bounded navigation plus verified source evidence."""

    if view != "legacy":
        from documa.codegraph.compact import compact_code_context
        from documa.core.token_counting import get_local_token_counter

        if token_counter is None:
            token_counter = get_local_token_counter()
        if token_counter is None:
            raise CodeGraphError("TOKEN_COUNTER_UNAVAILABLE", "A local tokenizer is required for compact views.")
        response_limit = max_response_tokens if max_response_tokens is not None else (600 if view == "map" else 2000)
        return compact_code_context(
            workspace_id, query, intent=intent, view=view, store=Path(store_dir).resolve(),
            counter=token_counter, response_limit=response_limit, scope_paths=scope_paths,
            anchor_from_diff=anchor_from_diff, cursor=cursor, symbols=symbols, targets=targets,
            max_hops=max_hops, max_nodes=max_nodes, max_evidence_blocks=max_evidence_blocks,
            include_possible=include_possible, expected_generation=expected_generation,
            total_max_tokens=total_max_tokens, total_max_bytes=total_max_bytes,
            base_ref=base_ref, head_ref=head_ref,
        )
    if scope_paths is not None or cursor is not None or anchor_from_diff:
        raise CodeGraphError("UNSUPPORTED_OPTION_COMBINATION", "These options require view=map or view=proof.")
    response_limit = 2000 if max_response_tokens is None else max_response_tokens
    if intent == "explore":
        if token_counter is None:
            raise CodeGraphError("TOKEN_COUNTER_UNAVAILABLE", "A local tokenizer is required for explore.")
        if response_limit < 1:
            raise CodeGraphError("CODE_GRAPH_LIMIT_INVALID", "Response token budget must be positive.")
    navigation = query_code_graph(
        workspace_id,
        query=query,
        intent=intent,
        symbols=symbols,
        targets=targets,
        max_hops=max_hops,
        max_nodes=max_nodes,
        max_evidence_blocks=max_evidence_blocks,
        include_possible=include_possible,
        expected_generation=expected_generation,
        max_navigation_tokens=max_navigation_tokens,
        max_navigation_bytes=max_navigation_bytes,
        token_counter=token_counter,
        store_dir=store_dir,
        base_ref=base_ref,
        head_ref=head_ref,
        _snapshot=_snapshot,
    )
    if navigation.get("status") == "error" or intent == "git_diff":
        return navigation
    actions = navigation.get("recommendedNext") or []
    block_ids = actions[0]["arguments"]["block_ids"] if actions else []
    evidence = (
        read_code_evidence(
            workspace_id,
            block_ids,
            expected_generation=str(navigation["generation"]),
            total_max_tokens=total_max_tokens,
            total_max_bytes=total_max_bytes,
            token_counter=token_counter,
            store_dir=store_dir,
            max_block_lines=24 if intent in {"explore", "tour"} else None,
        )
        if block_ids
        else {"blocks": [], "totalBytes": 0, "unreadBlockIds": []}
    )
    navigation["evidence"] = evidence
    navigation["recommendedNext"] = []
    if intent == "explore" and token_counter is not None:
        return _fit_explore_response(navigation, response_limit, token_counter, store_dir)
    return navigation
