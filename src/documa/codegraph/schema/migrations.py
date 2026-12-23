"""SQLite schema creation and migration for Code Graph."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from documa.codegraph.errors import CodeGraphError

from documa.codegraph.models import CODE_GRAPH_SCHEMA_VERSION
from documa.codegraph.repository import (
    _metadata,
    _set_metadata,
    archive_receipt_snapshot,
    graph_receipt_index_digest,
)


def _initialize(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        BEGIN IMMEDIATE;
        CREATE TABLE IF NOT EXISTS metadata (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS files (
            file_id TEXT PRIMARY KEY,
            relative_path TEXT NOT NULL UNIQUE,
            source_root TEXT NOT NULL,
            language TEXT NOT NULL,
            digest TEXT NOT NULL,
            parse_status TEXT NOT NULL,
            error_code TEXT,
            error_message TEXT
        );
        CREATE TABLE IF NOT EXISTS nodes (
            node_id TEXT PRIMARY KEY,
            file_id TEXT,
            kind TEXT NOT NULL,
            qualified_name TEXT NOT NULL,
            display_name TEXT NOT NULL,
            source_locator TEXT,
            content_hash TEXT,
            start_line INTEGER,
            end_line INTEGER,
            start_column INTEGER,
            end_column INTEGER,
            parent_id TEXT,
            signature TEXT,
            docstring TEXT,
            summary TEXT,
            role TEXT,
            metadata_json TEXT NOT NULL DEFAULT '{}',
            FOREIGN KEY(file_id) REFERENCES files(file_id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS nodes_qualified_idx ON nodes(qualified_name);
        CREATE INDEX IF NOT EXISTS nodes_lookup_idx ON nodes(kind,qualified_name);
        CREATE INDEX IF NOT EXISTS nodes_display_idx ON nodes(display_name);
        CREATE INDEX IF NOT EXISTS nodes_file_idx ON nodes(file_id);
        CREATE INDEX IF NOT EXISTS nodes_parent_idx ON nodes(parent_id);
        CREATE TABLE IF NOT EXISTS occurrences (
            occurrence_id TEXT PRIMARY KEY,
            file_id TEXT NOT NULL,
            source_node_id TEXT NOT NULL,
            role TEXT NOT NULL,
            text TEXT NOT NULL,
            start_line INTEGER NOT NULL,
            end_line INTEGER NOT NULL,
            start_column INTEGER,
            end_column INTEGER,
            metadata_json TEXT NOT NULL DEFAULT '{}',
            FOREIGN KEY(file_id) REFERENCES files(file_id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS occurrences_file_idx ON occurrences(file_id);
        CREATE INDEX IF NOT EXISTS occurrences_source_idx ON occurrences(source_node_id);
        CREATE INDEX IF NOT EXISTS occurrences_role_idx ON occurrences(role);
        CREATE TABLE IF NOT EXISTS structural_edges (
            edge_id TEXT PRIMARY KEY,
            source_node_id TEXT NOT NULL,
            target_node_id TEXT NOT NULL,
            type TEXT NOT NULL,
            resolution TEXT NOT NULL,
            resolver TEXT NOT NULL,
            occurrence_id TEXT,
            file_id TEXT,
            start_line INTEGER,
            end_line INTEGER,
            start_column INTEGER,
            end_column INTEGER,
            evidence_hash TEXT,
            confidence REAL,
            metadata_json TEXT NOT NULL DEFAULT '{}'
        );
        CREATE INDEX IF NOT EXISTS structural_edges_file_idx ON structural_edges(file_id);
        CREATE TABLE IF NOT EXISTS edges (
            edge_id TEXT PRIMARY KEY,
            source_node_id TEXT NOT NULL,
            target_node_id TEXT NOT NULL,
            type TEXT NOT NULL,
            resolution TEXT NOT NULL,
            resolver TEXT NOT NULL,
            occurrence_id TEXT,
            file_id TEXT,
            start_line INTEGER,
            end_line INTEGER,
            start_column INTEGER,
            end_column INTEGER,
            evidence_hash TEXT,
            confidence REAL,
            metadata_json TEXT NOT NULL DEFAULT '{}'
        );
        CREATE INDEX IF NOT EXISTS edges_source_idx ON edges(source_node_id, type);
        CREATE INDEX IF NOT EXISTS edges_target_idx ON edges(target_node_id, type);
        CREATE INDEX IF NOT EXISTS edges_type_idx ON edges(type, resolution);
        CREATE INDEX IF NOT EXISTS edges_file_idx ON edges(file_id);
        CREATE INDEX IF NOT EXISTS edges_occurrence_idx ON edges(occurrence_id);
        CREATE TABLE IF NOT EXISTS metrics (
            node_id TEXT PRIMARY KEY,
            fan_in INTEGER NOT NULL DEFAULT 0,
            fan_out INTEGER NOT NULL DEFAULT 0,
            afferent_coupling INTEGER NOT NULL DEFAULT 0,
            efferent_coupling INTEGER NOT NULL DEFAULT 0,
            instability REAL NOT NULL DEFAULT 0,
            cycle_id TEXT,
            cycle_size INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS blindspots (
            blindspot_id TEXT PRIMARY KEY,
            file_id TEXT NOT NULL,
            code TEXT NOT NULL,
            source_locator TEXT NOT NULL,
            start_line INTEGER,
            end_line INTEGER,
            start_column INTEGER,
            end_column INTEGER,
            expression TEXT NOT NULL DEFAULT '',
            metadata_json TEXT NOT NULL DEFAULT '{}',
            FOREIGN KEY(file_id) REFERENCES files(file_id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS blindspots_file_idx ON blindspots(file_id);
        CREATE TABLE IF NOT EXISTS changes (
            generation TEXT NOT NULL,
            change_type TEXT NOT NULL,
            entity_type TEXT NOT NULL,
            entity_id TEXT NOT NULL,
            before_json TEXT,
            after_json TEXT,
            PRIMARY KEY(generation, entity_type, entity_id, change_type)
        );
        CREATE TABLE IF NOT EXISTS enrichments (
            node_id TEXT NOT NULL,
            provider TEXT NOT NULL,
            provider_version TEXT NOT NULL,
            source_hash TEXT NOT NULL,
            summary TEXT NOT NULL,
            PRIMARY KEY(node_id, provider, provider_version, source_hash)
        );
        """
    )


def _create_receipt_tables(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE receipt_snapshots (
            index_digest TEXT PRIMARY KEY,
            generation TEXT NOT NULL,
            schema_version TEXT NOT NULL,
            files_json TEXT NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE receipt_blocks (
            index_digest TEXT NOT NULL,
            evidence_id TEXT NOT NULL,
            path TEXT NOT NULL,
            start_line INTEGER,
            end_line INTEGER,
            content_hash TEXT NOT NULL,
            PRIMARY KEY(index_digest, evidence_id),
            FOREIGN KEY(index_digest) REFERENCES receipt_snapshots(index_digest) ON DELETE CASCADE
        )
        """
    )


def _version(connection: sqlite3.Connection) -> int:
    return int(connection.execute("PRAGMA user_version").fetchone()[0])


def _check_version(version: int, *, allow_new: bool = False) -> None:
    if version > CODE_GRAPH_SCHEMA_VERSION:
        raise CodeGraphError(
            "CODE_GRAPH_VERSION_OUTDATED",
            f"Index schema {version} is newer than this Documa supports.",
        )
    if version not in {1, CODE_GRAPH_SCHEMA_VERSION} and not (
        allow_new and version == 0
    ):
        raise CodeGraphError(
            "CODE_GRAPH_VERSION_OUTDATED",
            "Index version is not supported. Rebuild it into a new store.",
        )


def _validate_integrity(connection: sqlite3.Connection) -> None:
    check = connection.execute("PRAGMA integrity_check").fetchone()[0]
    if (
        check != "ok"
        or connection.execute("PRAGMA foreign_key_check").fetchone() is not None
    ):
        raise CodeGraphError(
            "CODE_GRAPH_INTEGRITY_FAILED", "SQLite graph integrity verification failed."
        )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def backup_graph(connection: sqlite3.Connection, path: Path, version: int) -> Path:
    directory = path.parent
    pending = directory / f".graph-backup-{uuid4().hex}.tmp"
    try:
        with closing(sqlite3.connect(pending)) as backup:
            connection.backup(backup)
            _validate_integrity(backup)
        digest = _sha256(pending)
        target = directory / f"graph.v{version}-{digest}.sqlite"
        if target.exists() or target.is_symlink():
            if target.is_symlink() or _sha256(target) != digest:
                raise CodeGraphError(
                    "CODE_GRAPH_BACKUP_INVALID",
                    "An existing workspace backup failed its hash check.",
                )
        else:
            pending.replace(target)
        return target
    finally:
        pending.unlink(missing_ok=True)


def _migrate_v1(connection: sqlite3.Connection) -> None:
    _create_receipt_tables(connection)
    metadata = _metadata(connection)
    if metadata.get("active_generation"):
        files = dict(connection.execute("SELECT relative_path, digest FROM files"))
        scope = json.loads(metadata["scope"])
        analyzer = metadata.get("analyzer_version")
        prior = metadata.get("receipt_index_digest") or graph_receipt_index_digest(
            scope, files, "1", analyzer
        )
        archive_receipt_snapshot(
            connection,
            {**metadata, "schema_version": "1", "receipt_index_digest": prior},
        )
        upgraded = graph_receipt_index_digest(
            scope, files, str(CODE_GRAPH_SCHEMA_VERSION), analyzer
        )
        current = {
            "schema_version": str(CODE_GRAPH_SCHEMA_VERSION),
            "receipt_index_digest": upgraded,
        }
        _set_metadata(connection, current)
        archive_receipt_snapshot(connection, {**metadata, **current})


def _connect(path: Path) -> sqlite3.Connection:
    """Open a writer under the registered workspace lock."""
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        version = _version(connection)
        _check_version(version, allow_new=True)
        if (
            version == 0
            and connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' LIMIT 1"
            ).fetchone()
        ):
            raise CodeGraphError(
                "CODE_GRAPH_VERSION_OUTDATED",
                "Unversioned index. Rebuild into a new store.",
            )
        connection.execute("PRAGMA foreign_keys = ON")
        if version == 1:
            backup_graph(connection, path, version)
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                _migrate_v1(connection)
                _validate_integrity(connection)
                connection.execute(f"PRAGMA user_version = {CODE_GRAPH_SCHEMA_VERSION}")
        if version == 0:
            with connection:
                _initialize(connection)
                _create_receipt_tables(connection)
                connection.execute(f"PRAGMA user_version = {CODE_GRAPH_SCHEMA_VERSION}")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA synchronous = NORMAL")
        # Bound the writer page cache while reducing spills during bulk inserts.
        connection.execute("PRAGMA cache_size = -32768")
        return connection
    except BaseException:
        connection.close()
        raise


def open_readonly(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("BEGIN")
        _check_version(_version(connection))
        return connection
    except BaseException:
        connection.close()
        raise
