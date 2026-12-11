"""Synchronize and publish complete repository graph generations."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any, Iterable

from filelock import FileLock, Timeout

from documa.codegraph.document_adapter import RepositoryDocumentAdapter
from documa.codegraph.models import (
    CODE_GRAPH_ANALYZER_VERSION,
    CODE_GRAPH_SCHEMA_VERSION,
    CodeNode,
    CodeNodeKind,
    ParsedCodeFile,
    ParseStatus,
    stable_id,
)
from documa.codegraph.python_adapter import PythonCodeAdapter
from documa.codegraph.rust_adapter import RustCodeAdapter


from documa.codegraph.errors import CodeGraphError
from documa.codegraph.paths import (
    SYNC_LOCK_TIMEOUT_SECONDS,
    index_path,
    workspace_id_for_root,
)
from documa.codegraph.repository import (
    _apply_summary_enrichment,
    _insert_node,
    _insert_parsed,
    _local_resolution_files,
    _metadata,
    _record_changes,
    _resolve_graph,
    _set_metadata,
    _snapshot_edges,
    _snapshot_nodes,
    graph_counts,
    graph_coverage,
    graph_receipt_index_digest,
    archive_receipt_snapshot,
)
from documa.codegraph.schema.migrations import _connect
from documa.codegraph.scope import (
    _index_scope,
    _normalize_source_roots,
    _source_manifest,
    _source_root_for,
)


def sync_code_graph(
    root: str | Path,
    *,
    source_roots: Iterable[str | Path] | None = None,
    include: list[str] | None = None,
    exclude: list[str] | None = None,
    analysis_profile: str = "hybrid",
    store_dir: str | Path = ".documa",
    lock_timeout: float = SYNC_LOCK_TIMEOUT_SECONDS,
    enrichment_provider: Any = None,
    document_paths: Iterable[str] | None = None,
    languages: Iterable[str] | None = None,
    scip_path: str | Path | None = None,
    scip_commit: str | None = None,
    source_manifest_path: str | Path | None = None,
) -> dict[str, Any]:
    """Incrementally synchronize one Python repository into its derived graph."""

    if analysis_profile not in {"hybrid", "syntax"}:
        raise CodeGraphError(
            "CODE_ANALYSIS_PROFILE_INVALID",
            f"Unknown analysis profile: {analysis_profile}",
        )
    root_path = Path(root).resolve()
    if not root_path.is_dir():
        raise CodeGraphError(
            "CODE_ROOT_INVALID", f"Repository root is missing: {root_path}"
        )
    normalized_roots = _normalize_source_roots(root_path, source_roots)
    scope = _index_scope(
        root_path,
        normalized_roots,
        include,
        exclude,
        analysis_profile,
        document_paths,
        languages,
    )
    scope_json = json.dumps(
        scope, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    workspace_id = workspace_id_for_root(root_path)
    precise_index = None
    if any(value is not None for value in (scip_path, scip_commit, source_manifest_path)):
        if not scip_path or not scip_commit or not source_manifest_path:
            raise CodeGraphError("SCIP_OPTIONS_REQUIRED", "Provide the SCIP index, full commit ID, and source manifest together.")
        from documa.codegraph.scip_store import prepare_scip_index, publish_scip_index

        precise_index = prepare_scip_index(
            root_path, scope, workspace_id, Path(scip_path), scip_commit, Path(source_manifest_path),
        )
    workspace_node_id = stable_id("cws", workspace_id)
    path = index_path(workspace_id, store_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = FileLock(str(path.with_suffix(".lock")), timeout=lock_timeout)
    started = time.monotonic()
    try:
        with lock:
            digests = _source_manifest(root_path, scope)
            source_signature = "\n".join(
                f"{name}\0{digests[name]}" for name in sorted(digests)
            )
            generation = hashlib.sha256(
                f"{CODE_GRAPH_ANALYZER_VERSION}\0{scope_json}\0{source_signature}".encode(
                    "utf-8"
                )
            ).hexdigest()[:24]
            connection = _connect(path)
            try:
                current_metadata = _metadata(connection)
                previous_files = {
                    str(row["relative_path"]): row
                    for row in connection.execute(
                        "SELECT relative_path,digest,source_root FROM files"
                    )
                }
                previous_digests = {
                    name: row["digest"] for name, row in previous_files.items()
                }
                if (
                    current_metadata.get("active_generation") == generation
                    and previous_digests == digests
                ):
                    with connection:
                        enriched = _apply_summary_enrichment(
                            connection, enrichment_provider
                        )
                        scip_status = publish_scip_index(connection, precise_index) if precise_index else None
                    counts = graph_counts(connection)
                    return {
                        "status": "ok",
                        "workspace_id": workspace_id,
                        "generation": generation,
                        "previous_generation": current_metadata.get(
                            "previous_generation"
                        ),
                        "index_path": str(path),
                        "changed": False,
                        "parsed": 0,
                        "unchanged": len(digests),
                        "deleted": 0,
                        "enriched": enriched,
                        **({"scip": scip_status} if scip_status is not None else {}),
                        "coverage": graph_coverage(connection),
                        "duration_ms": round((time.monotonic() - started) * 1000, 3),
                        **counts,
                    }
                previous_scope = json.loads(current_metadata.get("scope", "{}"))
                reparse = (
                    current_metadata.get("analyzer_version")
                    != CODE_GRAPH_ANALYZER_VERSION
                    or previous_scope.get("adapters") != scope["adapters"]
                    or current_metadata.get("analysis_profile") != analysis_profile
                )
                deleted_paths = sorted(set(previous_files) - set(digests))
                adapter = PythonCodeAdapter()
                documents = RepositoryDocumentAdapter()
                rust_adapter = (
                    RustCodeAdapter() if "rust" in scope["languages"] else None
                )
                changed_manifests = any(
                    name.endswith("Cargo.toml")
                    and previous_digests.get(name) != digests.get(name)
                    for name in previous_digests.keys() | digests.keys()
                )
                parsed_files: list[tuple[ParsedCodeFile, Path]] = []
                warnings: list[dict[str, Any]] = []
                for relative, digest in digests.items():
                    candidate = root_path / relative
                    source_root = _source_root_for(candidate, normalized_roots)
                    previous = previous_files.get(relative)
                    if (
                        not reparse
                        and not (changed_manifests and relative.endswith(".rs"))
                        and previous is not None
                        and previous["digest"] == digest
                        and previous["source_root"] == source_root.as_posix()
                    ):
                        continue
                    try:
                        if rust_adapter is not None and rust_adapter.supports(relative):
                            parsed = rust_adapter.parse(
                                str(root_path),
                                str(source_root),
                                str(candidate),
                                workspace_id,
                            )
                        elif "python" in scope["languages"] and adapter.supports(
                            relative
                        ):
                            parsed = adapter.parse(
                                str(root_path),
                                str(source_root),
                                str(candidate),
                                workspace_id,
                            )
                        else:
                            parsed = documents.parse(root_path, candidate, workspace_id)
                    except FileNotFoundError as exc:
                        raise CodeGraphError(
                            "CODE_SOURCE_CHANGED_DURING_SYNC",
                            f"Source disappeared during graph sync: {relative}",
                        ) from exc
                    except OSError as exc:
                        raise CodeGraphError(
                            "CODE_GRAPH_SOURCE_UNAVAILABLE",
                            f"Could not read source: {relative}",
                        ) from exc
                    if digest != parsed.digest:
                        raise CodeGraphError(
                            "CODE_SOURCE_CHANGED_DURING_SYNC",
                            f"Source changed during graph sync: {relative}",
                        )
                    parsed_files.append((parsed, source_root))
                    if parsed.parse_status == ParseStatus.UNAVAILABLE:
                        warnings.append(
                            {
                                "code": parsed.error_code,
                                "source_locator": relative,
                                "message": parsed.error_message,
                            }
                        )
                old_nodes = _snapshot_nodes(connection)
                old_edges = _snapshot_edges(connection)
                dirty_files = None
                resolution_reason = "initial_or_analyzer_changed"
                if not reparse:
                    if deleted_paths or digests.keys() - previous_files.keys():
                        resolution_reason = "source_membership_changed"
                    elif not parsed_files:
                        dirty_files = set()
                        resolution_reason = "bindings_unchanged"
                    elif any(
                        parsed.language in {"rust", "cargo"}
                        or (rust_adapter and parsed.relative_path == "setup.py")
                        for parsed, _ in parsed_files
                    ):
                        resolution_reason = "rust_or_cargo_changed"
                    else:
                        dirty_files = _local_resolution_files(
                            connection, [parsed for parsed, _ in parsed_files]
                        )
                        resolution_reason = (
                            "global_bindings_changed"
                            if dirty_files is None
                            else "reverse_dependencies"
                        )
                with connection:
                    _insert_node(
                        connection,
                        CodeNode(
                            node_id=workspace_node_id,
                            kind=CodeNodeKind.WORKSPACE,
                            qualified_name=workspace_id,
                            display_name=root_path.name,
                            source_locator=".",
                            content_hash=f"sha256:{hashlib.sha256(source_signature.encode('utf-8')).hexdigest()}",
                            summary=f"Python workspace {root_path.name}.",
                            metadata={"analysisProfile": analysis_profile},
                        ),
                    )
                    for relative in deleted_paths:
                        row = connection.execute(
                            "SELECT file_id FROM files WHERE relative_path = ?",
                            (relative,),
                        ).fetchone()
                        if row:
                            file_id = str(row["file_id"])
                            connection.execute(
                                "DELETE FROM structural_edges WHERE file_id = ?",
                                (file_id,),
                            )
                            connection.execute(
                                "DELETE FROM files WHERE file_id = ?", (file_id,)
                            )
                    for parsed, source_root in parsed_files:
                        _insert_parsed(
                            connection, parsed, source_root, workspace_node_id
                        )
                    if dirty_files is None or dirty_files:
                        _resolve_graph(
                            connection,
                            root_path,
                            workspace_id,
                            workspace_node_id,
                            dirty_files,
                        )
                    enriched = _apply_summary_enrichment(
                        connection, enrichment_provider
                    )
                    change_counts = _record_changes(
                        connection, generation, old_nodes, old_edges
                    )
                    if _source_manifest(root_path, scope) != digests:
                        raise CodeGraphError(
                            "CODE_SOURCE_CHANGED_DURING_SYNC",
                            "Source manifest changed during graph sync.",
                        )
                    _set_metadata(
                        connection,
                        {
                            "schema_version": str(CODE_GRAPH_SCHEMA_VERSION),
                            "analyzer_version": CODE_GRAPH_ANALYZER_VERSION,
                            "workspace_id": workspace_id,
                            "workspace_root": str(root_path),
                            "analysis_profile": analysis_profile,
                            "scope": scope_json,
                            "previous_generation": current_metadata.get(
                                "active_generation", ""
                            ),
                            "active_generation": generation,
                            "source_tree_hash": f"sha256:{hashlib.sha256(source_signature.encode('utf-8')).hexdigest()}",
                            "receipt_index_digest": graph_receipt_index_digest(
                                scope,
                                digests,
                                str(CODE_GRAPH_SCHEMA_VERSION),
                                CODE_GRAPH_ANALYZER_VERSION,
                            ),
                            "updated_at": str(time.time()),
                        },
                    )
                    archive_receipt_snapshot(connection, _metadata(connection))
                    scip_status = publish_scip_index(connection, precise_index) if precise_index else None
                counts = graph_counts(connection)
                return {
                    "status": "ok" if not warnings else "warning",
                    "workspace_id": workspace_id,
                    "generation": generation,
                    "previous_generation": current_metadata.get("active_generation")
                    or None,
                    "source_tree_hash": _metadata(connection).get("source_tree_hash"),
                    "index_path": str(path),
                    "changed": True,
                    "parsed": len(parsed_files),
                    "unchanged": len(digests) - len(parsed_files),
                    "deleted": len(deleted_paths),
                    "warnings": warnings,
                    "enriched": enriched,
                    **({"scip": scip_status} if scip_status is not None else {}),
                    "changes": change_counts,
                    "resolution": {
                        "mode": "full"
                        if dirty_files is None
                        else "scoped"
                        if dirty_files
                        else "unchanged",
                        "files": len(digests)
                        if dirty_files is None
                        else len(dirty_files),
                        "reason": resolution_reason,
                    },
                    "duration_ms": round((time.monotonic() - started) * 1000, 3),
                    "coverage": graph_coverage(connection),
                    **counts,
                }
            finally:
                connection.close()
    except Timeout as exc:
        raise CodeGraphError(
            "CODE_GRAPH_LOCK_TIMEOUT", f"Timed out waiting for code graph lock: {path}"
        ) from exc
