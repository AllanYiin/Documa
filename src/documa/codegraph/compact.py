"""Budgeted symbol maps and source-backed repository responses."""

from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path, PurePosixPath
from typing import Any

from documa.codegraph.errors import CodeGraphError
from documa.codegraph.git_adapter import git_changes, git_commit, require_git_root
from documa.codegraph.query_store import _freshness, open_code_graph
from documa.codegraph.search import _DOCUMENT_TERMS, _terms, rank_entries
from documa.codegraph.service import _find_nodes, _metadata, query_code_graph, read_code_evidence
from documa.core.response_budget import compact_json, fit_response, request_digest
from documa.core.token_counting import TokenCounter
from documa.storage.continuation import open_cursor, seal_cursor


def _scope(paths: list[str] | None) -> tuple[str, ...]:
    prefixes = set()
    for path in paths or ():
        cleaned = path.replace("\\", "/")
        pure = PurePosixPath(cleaned)
        if pure.is_absolute() or not pure.parts or ".." in pure.parts or ":" in cleaned:
            raise CodeGraphError("CODE_GRAPH_SCOPE_INVALID", "Use relative paths inside the indexed repository.")
        prefixes.add(pure.as_posix())
    return tuple(sorted(prefixes))


def _in_scope(path: str | None, prefixes: tuple[str, ...]) -> bool:
    return not prefixes or bool(path and any(path == prefix or path.startswith(prefix + "/") for prefix in prefixes))


def _entry(node):
    result = {"id": node["nodeId"], "kind": node["kind"], "symbol": node["qualifiedName"]}
    if node.get("sourceLocator"):
        result["path"] = node["sourceLocator"]
    if node.get("sourceSpan"):
        result["line"] = node["sourceSpan"]["startLine"]
    if node.get("signature"):
        result["signature"] = node["signature"]
    if node.get("role"):
        result["role"] = node["role"]
    return result


def _source(block, *, revision=None):
    result = {
        "block_id": block["blockId"], "path": block["sourceLocator"],
        "span": block.get("sourceSpan"), "source_hash": block.get("sourceHash"),
        "kind": block.get("evidenceKind", "definition"),
    }
    if revision is not None:
        result["revision"] = revision
    if body := block.get("body"):
        result["text"] = body
    if block.get("completeBlock") is False:
        result["complete_block"] = False
    if "blob" in block:
        result["blob"] = block["blob"]
        result["column_encoding"] = block["columnEncoding"]
        result["scip_symbol"] = block["scipSymbol"]
    return result


def _fit_excerpt(source, counter, limit):
    if "text" in source and counter.count(compact_json(source)) > limit:
        # Keep the verified locator whole so the host can read the original
        # block separately. Cutting code mid-line would invalidate the span.
        source.pop("text")
        source["state"] = "located"
    return source


def _exports(connection, symbols, prefixes):
    matches = {}
    for symbol in symbols:
        if "." not in symbol or _find_nodes(connection, [symbol]):
            continue
        module, _, alias = symbol.rpartition(".")
        rows = [
            row for row in connection.execute(
                """SELECT edge.target_node_id, edge.occurrence_id,
                          exporter.source_locator AS export_path, target.source_locator AS target_path
                     FROM edges edge
                     JOIN occurrences occurrence ON occurrence.occurrence_id = edge.occurrence_id
                     JOIN nodes exporter ON exporter.node_id = edge.source_node_id
                     JOIN nodes target ON target.node_id = edge.target_node_id
                    WHERE edge.type = 'imports_symbol' AND edge.resolution IN ('EXACT', 'RESOLVED')
                      AND exporter.qualified_name = ?
                      AND json_extract(occurrence.metadata_json, '$.alias') = ?
                      AND target.source_locator IS NOT NULL
                    ORDER BY edge.edge_id""",
                (module, alias),
            )
            if _in_scope(row["export_path"], prefixes) and _in_scope(row["target_path"], prefixes)
        ]
        if len(rows) == 1:
            row = rows[0]
            matches[symbol] = (row["target_node_id"], row["occurrence_id"], row["export_path"])
    return matches


def _bounded_page(
    *, rows, page_size, snapshot, coverage, view, intent, position, revision,
    request, store, counter, response_limit,
):
    if position is not None and position.get("g") != revision:
        raise CodeGraphError("STALE_CURSOR", "The source changed. Restart the query.")
    offset = position["p"] if position is not None else 0

    def render(end):
        limited = end < len(rows)
        truncated = limited or coverage.get("candidates_limited", False)
        page = {
            "status": "partial" if truncated else "ok", "snapshot": snapshot,
            "intent": intent, "view": view, "coverage": coverage,
        }
        for section, row in rows[offset:end]:
            page.setdefault(section, []).append(row)
        if limited:
            page["continuation"] = {"cursor": seal_cursor(store, {"v": 1, "q": request, "g": revision, "p": end})}
        return fit_response(page, counter, response_limit, truncated=truncated)

    page_end = min(offset + page_size, len(rows))
    best = render(page_end)
    if best is None:
        low, high = offset + 1, page_end - 1
        while low <= high:
            midpoint = (low + high) // 2
            fitted = render(midpoint)
            if fitted is None:
                high = midpoint - 1
            else:
                best = fitted
                low = midpoint + 1
    if best is None:
        raise CodeGraphError("RESPONSE_BUDGET_TOO_SMALL", "Increase the response budget or reduce the query scope.")
    return best


def compact_code_context(
    workspace_id: str,
    query: str,
    *,
    intent: str,
    view: str,
    store: Path,
    counter: TokenCounter,
    response_limit: int,
    scope_paths: list[str] | None = None,
    anchor_from_diff: bool = False,
    cursor: str | None = None,
    symbols: list[str] | None = None,
    targets: list[str] | None = None,
    max_hops: int = 2,
    max_nodes: int = 24,
    max_evidence_blocks: int = 3,
    include_possible: bool = False,
    expected_generation: str | None = None,
    total_max_tokens: int | None = None,
    total_max_bytes: int | None = None,
    base_ref: str = "HEAD",
    head_ref: str = "worktree",
) -> dict[str, Any]:
    if view not in {"map", "proof"} or (view == "map" and intent not in {"lookup", "explore"}):
        raise CodeGraphError("CODE_GRAPH_VIEW_INVALID", "Use map with lookup or explore, or request proof.")
    if type(response_limit) is not int or not 256 <= response_limit <= 8192:
        raise CodeGraphError("CODE_GRAPH_LIMIT_INVALID", "Use a response budget between 256 and 8192 tokens.")
    prefixes = _scope(scope_paths)
    request = request_digest([
        str(store), workspace_id, intent, view, query, prefixes, symbols, targets,
        max_hops, max_nodes, max_evidence_blocks, include_possible, anchor_from_diff,
        base_ref, head_ref, response_limit, total_max_tokens, total_max_bytes,
    ])
    position = None
    if cursor is not None:
        try:
            position = open_cursor(store, cursor)
        except ValueError as exc:
            raise CodeGraphError("INVALID_CURSOR", str(exc)) from exc
        if position.get("v") != 1 or position.get("q") != request:
            raise CodeGraphError("INVALID_CURSOR", "Repeat the same workspace and query parameters.")
    selected = symbols or []
    anchors = set()
    precise_fallback = None
    navigation_intent = "explore" if view == "map" else intent
    with closing(open_code_graph(workspace_id, store)) as conn:
        metadata = _metadata(conn)
        generation = metadata["active_generation"]
        if expected_generation is not None and generation != expected_generation:
            raise CodeGraphError("CODE_GRAPH_STALE", "The indexed generation has changed.")
        if navigation_intent not in {"explore", "tour", "git_diff"}:
            if _freshness(conn, metadata)["state"] != "fresh":
                raise CodeGraphError("CODE_GRAPH_STALE", "Synchronize this workspace before querying.")
        if intent in {"lookup", "explore"} and not anchor_from_diff and metadata.get("scope"):
            from documa.codegraph.scip_store import query_scip_index

            precise, precise_fallback = query_scip_index(
                conn, Path(metadata["workspace_root"]), json.loads(metadata["scope"]),
                selected or ([query.strip()] if query.strip() else []), head_ref, prefixes,
            )
            if precise is not None:
                pinned = precise["revision"]
                snapshot = {
                    "kind": "code", "scope_id": workspace_id, "generation": generation,
                    "revision": pinned, "index_sha256": precise["index_sha256"],
                }
                rows = [("entries", entry) for entry in precise["entries"]]
                if view == "proof":
                    spent_bytes = spent_tokens = 0
                    for block in precise["evidence"]:
                        source = _fit_excerpt(_source(block, revision=pinned), counter, int(response_limit * 0.65))
                        if "text" in source:
                            size = len(source["text"].encode("utf-8"))
                            tokens = counter.count(source["text"])
                            if ((total_max_bytes is not None and spent_bytes + size > total_max_bytes)
                                    or (total_max_tokens is not None and spent_tokens + tokens > total_max_tokens)):
                                source.pop("text")
                                source["state"] = "located"
                            else:
                                spent_bytes += size
                                spent_tokens += tokens
                        rows.append(("evidence", source))
                precise_revision = request_digest([
                    snapshot, [entry["id"] for entry in precise["entries"]],
                    [block["blockId"] for block in precise["evidence"]],
                ])
                return _bounded_page(
                    rows=rows, page_size=6, snapshot=snapshot, coverage=precise["coverage"],
                    view=view, intent=intent, position=position, revision=precise_revision,
                    request=request, store=store, counter=counter, response_limit=response_limit,
                )
        if anchor_from_diff:
            root = Path(metadata["workspace_root"])
            require_git_root(root)
            base = git_commit(root, base_ref)
            head = head_ref if head_ref == "worktree" else git_commit(root, head_ref)
            anchors = {
                path for change in git_changes(root, base, head)
                for path in (change.after, change.before) if path and _in_scope(path, prefixes)
            }
        aliases = _exports(conn, selected, prefixes)
        selected = [aliases[name][0] if name in aliases else name for name in selected]
        scoped = None
        if prefixes:
            scoped = {
                row["source_locator"] for row in conn.execute(
                    "SELECT DISTINCT source_locator FROM nodes WHERE source_locator IS NOT NULL"
                ) if _in_scope(row["source_locator"], prefixes)
            }
        if (view == "map" or intent == "explore") and not _find_nodes(conn, selected):
            selected = rank_entries(conn, query, limit=3, scoped_paths=scoped, preferred_paths=anchors)

    navigation = query_code_graph(
        workspace_id, query=query, intent=navigation_intent, symbols=selected or None,
        targets=targets, max_hops=min(max_hops, 2) if view == "map" else max_hops,
        max_nodes=max_nodes, max_evidence_blocks=max_evidence_blocks,
        include_possible=include_possible, store_dir=store, expected_generation=generation,
        base_ref=base_ref, head_ref=head_ref, _scoped_paths=scoped, _git_path_prefixes=prefixes,
    )
    if navigation.get("status") == "error":
        raise CodeGraphError(navigation["code"], "Synchronize this workspace before querying.")
    snapshot = {
        "kind": "code", "scope_id": workspace_id, "generation": generation,
        **{key: navigation[key] for key in ("base", "head") if key in navigation},
    }
    revision = request_digest([snapshot, sorted(anchors), navigation.get("sourceTreeHash")])
    nodes = [node for node in navigation.get("nodes", []) if _in_scope(node.get("sourceLocator"), prefixes)]
    entries = [_entry(node) for node in nodes]
    for entry in entries:
        if "signature" in entry and counter.count(entry["signature"]) > min(120, response_limit // 3):
            entry.pop("signature")
    node_ids = {node["nodeId"] for node in nodes}
    relations = [
        {"from": edge["sourceNodeId"], "to": edge["targetNodeId"], "type": edge["type"],
         "resolution": edge["resolution"], **({"block_id": occ} if (occ := edge["evidence"].get("occurrenceId")) else {})}
        for edge in navigation.get("edges", [])
        if edge["sourceNodeId"] in node_ids and edge["targetNodeId"] in node_ids
    ]
    for alias, (target, occurrence, path) in aliases.items():
        if target in node_ids:
            relations.append({"symbol": alias, "to": target, "type": "re_export", "resolution": "RESOLVED", "path": path, "block_id": occurrence})
    evidence = []
    if view == "proof" and intent != "git_diff":
        rec = navigation.get("recommendedNext", [])
        definition_ids = rec[0]["arguments"]["block_ids"] if rec else []
        occurrences = [link["block_id"] for link in relations if "block_id" in link]
        if intent in {"explore", "tour"} and not aliases:
            blocks = definition_ids
            if intent == "explore" and _terms(query) & _DOCUMENT_TERMS:
                documents = [node["nodeId"] for node in nodes[:3] if node["kind"] == "document_block"]
                blocks = list(dict.fromkeys([*documents, *blocks]))
        else:
            blocks = list(dict.fromkeys([*definition_ids[:1], *occurrences[:1], *definition_ids[1:]]))
        blocks = blocks[:max_evidence_blocks]
        if blocks:
            read = read_code_evidence(
                workspace_id, blocks, expected_generation=generation, token_counter=counter,
                total_max_tokens=total_max_tokens, total_max_bytes=total_max_bytes,
                store_dir=store, max_block_lines=24,
            )
            evidence = [
                _fit_excerpt(_source(block), counter, int(response_limit * 0.65))
                for block in read["blocks"] if _in_scope(block.get("sourceLocator"), prefixes)
            ]
    changes = []
    if intent == "git_diff":
        for change in navigation.get("changes", []):
            entry = {"change_type": change["changeType"]}
            for side, key in (("before", "base"), ("after", "head")):
                path = change.get(side + "Path")
                if path and _in_scope(path, prefixes):
                    entry[side] = {"path": path, "revision": navigation[key], "lines": change[side + "Lines"]}
                    entry[side]["evidence"] = [
                        _fit_excerpt(_source(block, revision=navigation[key]), counter, response_limit // 4)
                        for block in change.get(side + "Evidence", [])[:1]
                        if _in_scope(block.get("sourceLocator"), prefixes)
                    ]
            if len(entry) > 1:
                changes.append(entry)

    coverage = {
        "uncertainty_count": navigation.get("uncertaintyReceipt", {}).get("count", 0),
        "candidates_limited": bool(navigation.get("truncated") or len(nodes) >= max_nodes),
    }
    gaps = list(dict.fromkeys(
        issue["code"] for issue in navigation.get("uncertaintyReceipt", {}).get("items", [])
    ))
    if gaps:
        coverage["gaps"] = gaps[:5]
    if precise_fallback:
        coverage["precise_index_fallback"] = precise_fallback
    if intent == "git_diff":
        coverage["revisions"] = navigation.get("coverage", {})
    if intent in {"lookup", "explore"} and not entries:
        coverage["no_anchors"] = True
    if intent == "git_diff":
        rows = [("changes", value) for value in changes]
        page_size = 2
    else:
        # Keep the highest-ranked entry points, their short evidence, and a
        # few immediate links together before offering the wider graph.
        rows = [("entries", value) for value in entries[:3]]
        rows += [("evidence", value) for value in evidence]
        rows += [("relations", value) for value in relations[:2]]
        page_size = max(1, len(rows))
        rows += [("entries", value) for value in entries[3:]]
        rows += [("relations", value) for value in relations[2:]]

    return _bounded_page(
        rows=rows, page_size=page_size, snapshot=snapshot, coverage=coverage,
        view=view, intent=intent, position=position, revision=revision,
        request=request, store=store, counter=counter, response_limit=response_limit,
    )
