"""Open stable graph snapshots and manage the registered derived index."""

from __future__ import annotations

import json
import sqlite3
import re
from contextlib import closing
from pathlib import Path
from typing import Any

from filelock import FileLock, Timeout


from documa.codegraph.errors import CodeGraphError
from documa.codegraph.paths import SYNC_LOCK_TIMEOUT_SECONDS, index_path
from documa.codegraph.repository import _metadata, graph_counts, graph_coverage
from documa.codegraph.schema.migrations import (
    _check_version,
    _connect,
    _sha256,
    _validate_integrity,
    _version,
    backup_graph,
    open_readonly,
)
from documa.codegraph.scope import (
    _index_scope,
    _normalize_source_roots,
    _source_manifest,
)


def open_code_graph(
    workspace_id: str, store_dir: str | Path = ".documa"
) -> sqlite3.Connection:
    path = index_path(workspace_id, store_dir)
    if not path.is_file():
        raise CodeGraphError(
            "CODE_GRAPH_NOT_FOUND",
            f"Code graph index not found for workspace: {workspace_id}",
        )
    connection = open_readonly(path)
    if not connection.execute(
        "SELECT 1 FROM metadata WHERE key = 'active_generation'"
    ).fetchone():
        connection.close()
        raise CodeGraphError(
            "CODE_GRAPH_NOT_FOUND",
            f"Code graph index is empty for workspace: {workspace_id}",
        )
    return connection


def _freshness(
    connection: sqlite3.Connection, metadata: dict[str, str]
) -> dict[str, Any]:
    if "scope" not in metadata:
        return {"state": "stale", "reason": "index_scope_missing"}
    root = Path(metadata["workspace_root"])
    scope = json.loads(metadata["scope"])
    try:
        roots = _normalize_source_roots(root, scope["source_roots"])
        current = _index_scope(
            root,
            roots,
            scope["include"],
            scope["exclude"],
            scope["analysis_profile"],
            scope.get("document_paths"),
            scope.get("languages"),
        )
        if current["adapters"] != scope["adapters"]:
            return {"state": "stale", "reason": "adapter_version_changed"}
        if current != scope:
            return {"state": "stale", "reason": "scope_changed"}
        observed = _source_manifest(root, current)
    except CodeGraphError as exc:
        return {"state": "stale", "reason": exc.code}
    indexed = {
        row["relative_path"]: row["digest"]
        for row in connection.execute("SELECT relative_path,digest FROM files")
    }
    if indexed == observed:
        return {"state": "fresh"}
    return {
        "state": "stale",
        "reason": "source_manifest_changed",
        "added": len(observed.keys() - indexed.keys()),
        "removed": len(indexed.keys() - observed.keys()),
        "modified": sum(
            indexed[name] != observed[name] for name in observed.keys() & indexed.keys()
        ),
    }


def code_graph_status(
    workspace_id: str, store_dir: str | Path = ".documa"
) -> dict[str, Any]:
    connection = open_code_graph(workspace_id, store_dir)
    try:
        metadata = _metadata(connection)
        return {
            "status": "ok",
            **metadata,
            **graph_counts(connection),
            "coverage": graph_coverage(connection),
            "freshness": _freshness(connection, metadata),
        }
    finally:
        connection.close()


def clear_code_graph(
    workspace_id: str, store_dir: str | Path = ".documa"
) -> dict[str, Any]:
    """Atomically clear only a registered workspace's derived records."""
    path = index_path(workspace_id, Path(store_dir).resolve())
    if not path.is_file():
        return {"status": "ok", "workspace_id": workspace_id, "cleared": False}
    if path.resolve() != path:
        raise CodeGraphError(
            "CODE_GRAPH_STORE_INVALID",
            "Code graph index path resolves outside its registered location.",
        )
    try:
        with FileLock(
            str(path.with_suffix(".lock")), timeout=SYNC_LOCK_TIMEOUT_SECONDS
        ):
            try:
                reader = open_code_graph(workspace_id, store_dir)
            except CodeGraphError as exc:
                if exc.code == "CODE_GRAPH_NOT_FOUND":
                    return {
                        "status": "ok",
                        "workspace_id": workspace_id,
                        "cleared": False,
                    }
                raise
            try:
                if _metadata(reader).get("workspace_id") != workspace_id:
                    raise CodeGraphError(
                        "CODE_GRAPH_STORE_INVALID",
                        "Index metadata does not match the requested workspace.",
                    )
            finally:
                reader.close()
            connection = _connect(path)
            try:
                with connection:
                    from documa.codegraph.scip_store import clear_scip_indexes

                    connection.execute("BEGIN IMMEDIATE")
                    clear_scip_indexes(connection)
                    for table in (
                        "edges",
                        "structural_edges",
                        "metrics",
                        "blindspots",
                        "changes",
                        "enrichments",
                        "occurrences",
                        "nodes",
                        "files",
                        "receipt_snapshots",
                        "metadata",
                    ):
                        connection.execute(f"DELETE FROM {table}")
                return {"status": "ok", "workspace_id": workspace_id, "cleared": True}
            finally:
                connection.close()
    except Timeout as exc:
        raise CodeGraphError(
            "CODE_GRAPH_LOCK_TIMEOUT", f"Timed out waiting for code graph lock: {path}"
        ) from exc


def restore_code_graph_backup(
    workspace_id: str,
    backup: str | Path,
    store_dir: str | Path = ".documa",
) -> dict[str, Any]:
    """Restore a verified derived-index backup under the registered workspace lock."""
    path = index_path(workspace_id, Path(store_dir).resolve())
    savepoint = Path(backup).resolve()
    filename = re.fullmatch(r"graph\.v([0-9]+)-([0-9a-f]{64})\.sqlite", savepoint.name)
    if (
        savepoint.parent != path.parent
        or not filename
        or not savepoint.is_file()
        or path.resolve() != path
    ):
        raise CodeGraphError(
            "CODE_GRAPH_BACKUP_INVALID",
            "Select a versioned backup in the registered workspace index directory.",
        )
    try:
        with FileLock(
            str(path.with_suffix(".lock")), timeout=SYNC_LOCK_TIMEOUT_SECONDS
        ):
            if _sha256(savepoint) != filename[2]:
                raise CodeGraphError(
                    "CODE_GRAPH_BACKUP_INVALID",
                    "The workspace backup hash did not match.",
                )
            with closing(open_readonly(savepoint)) as reader:
                observed_version = _version(reader)
                if (
                    observed_version != int(filename[1])
                    or _metadata(reader).get("workspace_id") != workspace_id
                ):
                    raise CodeGraphError(
                        "CODE_GRAPH_BACKUP_INVALID",
                        "Backup schema or workspace identity did not match.",
                    )
                _validate_integrity(reader)
                with closing(sqlite3.connect(path)) as destination:
                    previous = _version(destination)
                    _check_version(previous, allow_new=True)
                    if previous != 0:
                        recorded = dict(
                            destination.execute("SELECT key,value FROM metadata")
                        ).get("workspace_id")
                        if recorded is not None and recorded != workspace_id:
                            raise CodeGraphError(
                                "CODE_GRAPH_STORE_INVALID",
                                "The destination index belongs to another workspace.",
                            )
                        backup_graph(destination, path, previous)
                    elif destination.execute(
                        "SELECT 1 FROM sqlite_master WHERE type = 'table' LIMIT 1"
                    ).fetchone():
                        raise CodeGraphError(
                            "CODE_GRAPH_VERSION_OUTDATED",
                            "Unversioned index. Restore into a new store.",
                        )
                    reader.backup(destination)
            return {
                "status": "ok",
                "workspace_id": workspace_id,
                "schema_version": observed_version,
                "restored": True,
            }
    except Timeout as exc:
        raise CodeGraphError(
            "CODE_GRAPH_LOCK_TIMEOUT", f"Timed out waiting for code graph lock: {path}"
        ) from exc
