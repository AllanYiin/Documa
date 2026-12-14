"""Portable Collection snapshots with a lossless, page- and block-addressable IR."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
import sys
from collections import OrderedDict
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import local
from typing import Any, Iterator
from uuid import uuid4

from filelock import FileLock, Timeout

from documa.core.ir_fragments import IRFragment, assemble_ir, encode_json, fragment_ir, semantic_digest
from documa.core.fingerprints import stable_simhash
from documa.core.search_filters import BlockMetadata
from documa.core.serialization import document_from_plain_data
from documa.pipeline.document_index import IndexedDocument, _candidate_match, searchable_fields
from documa.search import hnsw
from documa.search.sidecar import APPLICATION_ID as _ROUTE_ID
from documa.search.sidecar import SEARCH_INDEX_VERSION, rank_route_rows, source_digest

_APPLICATION_ID = 0x44434D43
_FORMAT_VERSION = 1
_READERS = local()
_SCHEMA = """
CREATE TABLE packed_header (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    uuid TEXT NOT NULL, collection_id TEXT NOT NULL, generation INTEGER NOT NULL,
    state TEXT NOT NULL, source_manifest TEXT NOT NULL, include_sources INTEGER NOT NULL,
    fork_pending INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE packed_documents (
    document_id TEXT NOT NULL, revision INTEGER NOT NULL,
    status TEXT NOT NULL, entry BLOB NOT NULL, envelope BLOB, ir_digest TEXT, source_blob TEXT,
    PRIMARY KEY (document_id, revision)
);
CREATE TABLE packed_secrets (name TEXT PRIMARY KEY, value BLOB NOT NULL);
CREATE UNIQUE INDEX packed_document_active ON packed_documents(document_id) WHERE status = 'active';
CREATE TABLE packed_fragments (
    document_id TEXT NOT NULL, revision INTEGER NOT NULL,
    kind TEXT NOT NULL, owner INTEGER NOT NULL, ordinal INTEGER NOT NULL, identity TEXT, payload BLOB NOT NULL,
    PRIMARY KEY (document_id, revision, kind, owner, ordinal),
    FOREIGN KEY (document_id, revision) REFERENCES packed_documents(document_id, revision) ON DELETE CASCADE
) WITHOUT ROWID;
CREATE INDEX packed_fragment_identity ON packed_fragments(document_id, revision, kind, identity);
CREATE TABLE packed_table_lookup (
    document_id TEXT NOT NULL, revision INTEGER NOT NULL, kind TEXT NOT NULL,
    owner INTEGER NOT NULL, ordinal INTEGER NOT NULL, source_block_id TEXT NOT NULL,
    PRIMARY KEY (document_id, revision, kind, owner, ordinal),
    FOREIGN KEY (document_id, revision, kind, owner, ordinal)
        REFERENCES packed_fragments(document_id, revision, kind, owner, ordinal) ON DELETE CASCADE
);
CREATE INDEX packed_tables_by_block ON packed_table_lookup(document_id,revision,source_block_id);
CREATE TABLE packed_block_search (
    rowid INTEGER PRIMARY KEY, document_id TEXT NOT NULL, block_id TEXT NOT NULL,
    characters INTEGER NOT NULL, fingerprint TEXT NOT NULL, text TEXT NOT NULL, UNIQUE(document_id, block_id)
);
CREATE VIRTUAL TABLE packed_trigrams USING fts5(text, tokenize='trigram case_sensitive 1', content='');
CREATE TABLE packed_routes (
    document_id TEXT PRIMARY KEY, graph BLOB NOT NULL
);
CREATE TABLE packed_blobs (digest TEXT PRIMARY KEY, content BLOB NOT NULL);
CREATE TABLE packed_assets (
    document_id TEXT NOT NULL, revision INTEGER NOT NULL, path TEXT NOT NULL, digest TEXT NOT NULL,
    PRIMARY KEY (document_id, revision, path),
    FOREIGN KEY (document_id, revision) REFERENCES packed_documents(document_id, revision) ON DELETE CASCADE,
    FOREIGN KEY (digest) REFERENCES packed_blobs(digest)
);
"""


class CollectionStoreError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _decoded(data: bytes) -> Any:
    sys.audit("documa.collection.decode", len(data))
    return json.loads(data)


def _connection(path: Path, mode: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path.as_uri() + f"?mode={mode}", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _header(conn: sqlite3.Connection, *, ready: bool = True) -> sqlite3.Row:
    try:
        if conn.execute("PRAGMA application_id").fetchone()[0] != _APPLICATION_ID:
            raise CollectionStoreError("COLLECTION_FILE_INVALID", "Expected a Documa Collection file")
        if conn.execute("PRAGMA user_version").fetchone()[0] != _FORMAT_VERSION:
            raise CollectionStoreError("COLLECTION_FORMAT_UNSUPPORTED", "Unsupported Documa Collection format")
        header = conn.execute("SELECT * FROM packed_header WHERE singleton=1").fetchone()
    except sqlite3.Error as exc:
        raise CollectionStoreError("COLLECTION_FILE_INVALID", str(exc)) from exc
    if header is None or (ready and header["state"] != "ready"):
        raise CollectionStoreError("COLLECTION_NOT_READY", "The Collection has not completed verification")
    return header


def _identity_generation(conn: sqlite3.Connection, header: sqlite3.Row) -> str:
    index = conn.execute("SELECT generation FROM collections WHERE collection_id=?", (header["collection_id"],))
    generation = index.fetchone()
    if generation is None:
        raise CollectionStoreError("COLLECTION_FILE_INVALID", "Missing Collection index generation")
    return f"{header['uuid']}:{header['generation']}:{generation[0]}"


class CollectionStore:
    """Explicit handle to a verified single Collection file."""

    def __init__(self, path: Path, read_only: bool):
        self.path = path.absolute()
        self.read_only = read_only

    @classmethod
    def open(cls, path: str | Path, *, read_only: bool = True) -> CollectionStore:
        store = cls(Path(path), read_only)
        with store.connection() as conn:
            _header(conn)
        return store

    @contextmanager
    def connection(self, *, write: bool = False, reuse: bool = False) -> Iterator[sqlite3.Connection]:
        if write and self.read_only:
            raise CollectionStoreError("COLLECTION_READ_ONLY", "Open the Collection for writing explicitly")
        if reuse and not write:
            with self._reusable_reader() as reader:
                yield reader
            return
        try:
            conn = _connection(self.path, "rw" if write else "ro")
        except sqlite3.Error as exc:
            raise CollectionStoreError("COLLECTION_OPEN_FAILED", str(exc)) from exc
        with closing(conn):
            yield conn

    @contextmanager
    def _reusable_reader(self):
        cache = getattr(_READERS, "connections", None)
        if cache is None:
            cache = _READERS.connections = OrderedDict()
        try:
            stat = self.path.stat()
            identity = stat.st_dev, stat.st_ino
            entry = cache.get(self.path)
            if entry is not None and entry[1].in_transaction:
                with closing(_connection(self.path, "ro")) as conn:
                    yield conn
                return
            if entry is None or entry[0] != identity:
                if entry is not None:
                    cache.pop(self.path)[1].close()
                cache[self.path] = identity, _connection(self.path, "ro")
            cache.move_to_end(self.path)
            while len(cache) > 4:
                cache.popitem(last=False)[1][1].close()
        except (OSError, sqlite3.Error) as exc:
            raise CollectionStoreError("COLLECTION_OPEN_FAILED", str(exc)) from exc
        conn = cache[self.path][1]
        try:
            yield conn
        finally:
            conn.rollback()

    def close(self) -> None:
        """Close this file's reusable reader on the calling thread."""
        cache = getattr(_READERS, "connections", {})
        entry = cache.pop(self.path, None)
        if entry is not None:
            entry[1].close()

    def __enter__(self) -> CollectionStore:
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def inspect(self) -> dict[str, Any]:
        with self.connection() as conn:
            conn.execute("BEGIN")
            header = _header(conn)
            count = conn.execute("SELECT count(*) FROM packed_documents WHERE status='active'").fetchone()[0]
            return {
                "status": "ok", "path": str(self.path), "format_version": _FORMAT_VERSION,
                "collection_id": header["collection_id"], "collection_uuid": header["uuid"],
                "generation": header["generation"], "document_count": count,
                "includes_originals": bool(header["include_sources"]),
                "index_generation": _identity_generation(conn, header),
            }

    def export_ir(self, document_id: str) -> dict[str, Any]:
        with self.connection() as conn:
            conn.execute("BEGIN")
            row = _active_document(conn, document_id)
            return _assemble(conn, row)

    def search(self, **options: Any) -> dict[str, Any]:
        with self.connection(reuse=True) as conn:
            conn.execute("BEGIN")
            return self.search_at(conn, **options)

    def search_at(self, conn: sqlite3.Connection, **options: Any) -> dict[str, Any]:
        from documa.collections.sqlite_index import search_collection

        header = _header(conn)
        requested = options.pop("collection_id", None)
        if requested is not None and requested != header["collection_id"]:
            return {"status": "error", "code": "COLLECTION_INDEX_NOT_FOUND", "message": str(requested)}
        return search_collection(
            self.path, collection_id=header["collection_id"], _connection=conn, _packed=self,
            _packed_generation=_identity_generation(conn, header), **options,
        )

    def continuation_context(self, conn: sqlite3.Connection) -> tuple[str, str, bytes]:
        header = _header(conn)
        key = conn.execute("SELECT value FROM packed_secrets WHERE name='continuation'").fetchone()
        if key is None or len(key[0]) != 32:
            raise CollectionStoreError("COLLECTION_FILE_INVALID", "Missing continuation key")
        return header["collection_id"], _identity_generation(conn, header), key[0]

    def rebuild_topics(self, enabled: bool) -> dict[str, Any]:
        from documa.collections.topics import refresh_collection_topics

        with self._write(None) as (conn, header):
            result = refresh_collection_topics(
                conn, self.path, header["collection_id"], enabled=enabled,
                source_metadata=lambda doc: _metadata_only(conn, doc),
            )
            _advance_header(conn, header)
            return {"status": "ok", "collection_id": header["collection_id"], "topics": result}

    def snapshot(self, output: str | Path) -> dict[str, Any]:
        """Publish a transaction-consistent copy which can be moved as one file."""
        output = Path(output).absolute()
        if output.exists() or output.is_symlink():
            raise CollectionStoreError("COLLECTION_DESTINATION_EXISTS", f"Destination exists: {output}")
        output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".documa-snapshot-", dir=output.parent) as folder:
            stage = Path(folder) / "snapshot.sqlite3"
            with self.connection() as source:
                source.execute("BEGIN")
                expected = _identity_generation(source, _header(source))
                with closing(sqlite3.connect(stage)) as target:
                    target.row_factory = sqlite3.Row
                    source.backup(target)
                    if target.execute("PRAGMA journal_mode=DELETE").fetchone()[0] != "delete":
                        raise CollectionStoreError("COLLECTION_SNAPSHOT_FAILED", "Snapshot journal could not be closed")
                    target.execute("PRAGMA foreign_keys=ON")
                    actual = _identity_generation(target, _header(target))
                    if actual != expected:
                        raise CollectionStoreError("COLLECTION_SOURCE_CHANGED", "Snapshot generation does not match")
                    _checked(target)
                    with target:
                        target.execute("UPDATE packed_header SET fork_pending=1")
            if any(stage.with_name(stage.name + suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
                raise CollectionStoreError("COLLECTION_SNAPSHOT_FAILED", "Snapshot still depends on a journal")
            _publish(stage, output)
        return {**CollectionStore.open(output).inspect(), "snapshot": True}

    def document_projection(self, document_id: str, terms: tuple[str, ...]) -> IndexedDocument:
        with self.connection() as conn:
            conn.execute("BEGIN")
            _header(conn)
            row = _active_document(conn, document_id)
            header, _ = _decoded(row["envelope"])
            header["document_blocks"] = [
                _decoded(record[0])
                for record in conn.execute(
                    "SELECT payload FROM packed_fragments WHERE document_id=? AND revision=? "
                    "AND kind='document_blocks' ORDER BY ordinal",
                    (document_id, row["revision"]),
                )
            ]
            document = document_from_plain_data(header)
            metadata = conn.execute(
                "SELECT blocks.block_id, blocks.block_type, packed_block_search.characters, "
                "filter.physical_pages_json, filter.doc_region, filter.confidence, filter.languages_json, filter.ocr "
                "FROM packed_block_search JOIN blocks ON blocks.registry_document_id=packed_block_search.document_id "
                "AND blocks.block_id=packed_block_search.block_id "
                "JOIN block_filter_metadata AS filter ON filter.source_rowid=blocks.rowid "
                "WHERE packed_block_search.document_id=?", (document_id,),
            ).fetchall()
            match = _candidate_match(terms)
            if match:
                candidate_join = "JOIN packed_trigrams ON packed_trigrams.rowid=packed_block_search.rowid"
                candidate_where = " AND packed_trigrams MATCH ?"
                arguments = (document_id, match)
            else:
                candidate_join, candidate_where, arguments = "", "", (document_id,)
            candidates = conn.execute(
                "SELECT s.block_id, blocks.body, s.fingerprint FROM "
                "(SELECT packed_block_search.* FROM packed_block_search "
                f"{candidate_join} WHERE document_id=?{candidate_where}) AS s "
                "JOIN blocks ON blocks.registry_document_id=s.document_id AND blocks.block_id=s.block_id", arguments,
            ).fetchall()
            return IndexedDocument(
                document, row["ir_digest"],
                {
                    key: BlockMetadata(
                        pages=tuple(json.loads(pages)), block_type=kind, doc_region=region,
                        confidence=confidence, languages=tuple(json.loads(languages)),
                        ocr=None if ocr is None else bool(ocr),
                    )
                    for key, kind, _, pages, region, confidence, languages, ocr in metadata
                },
                {item[0]: item[2] for item in metadata},
                {item[0]: item[1] for item in candidates},
                {item[0]: int(item[2], 16) for item in candidates},
            )

    def route_sections(
        self, document_id: str, terms: list[str], scope_block_id: str | None, *, generation: str,
    ) -> list[dict]:
        with self.connection(reuse=True) as conn:
            conn.execute("BEGIN")
            if _identity_generation(conn, _header(conn)) != generation:
                raise CollectionStoreError("SEARCH_CURSOR_INVALID", "Collection changed while searching")
            row = conn.execute("SELECT graph FROM packed_routes WHERE document_id=?", (document_id,)).fetchone()
            if row is None:
                return []
            routes, entry, level, vectors, edges = _decoded(row[0])

        def score(query_terms, allowed, limit):
            query = hnsw.vectorize([(" ".join(query_terms), 1.0)])
            if not entry or not allowed or not any(query):
                return {}
            nearest = hnsw.search(
                query, entry_id=entry, max_level=level, ef=max(hnsw.EF_SEARCH, limit * 4),
                vector_for=lambda identity: hnsw.unpack(bytes.fromhex(vectors[identity])),
                edges_for=lambda identity, height: set(edges.get(identity, {}).get(str(height), [])),
            )
            return {identity: max(0.0, 1.0 - distance) for distance, identity in nearest
                    if identity in allowed and 1.0 - distance >= hnsw.MIN_SIMILARITY}

        return rank_route_rows(routes, terms, score, scope_block_id=scope_block_id)

    def read_document(self, document_id: str, block_ids: list[str], *, children: bool = False, full: bool = False):
        with self.connection(reuse=True) as conn:
            conn.execute("BEGIN")
            _header(conn)
            return self.read_document_at(conn, document_id, block_ids, children=children, full=full)

    def read_document_at(
        self, conn: sqlite3.Connection, document_id: str, block_ids: list[str], *,
        children: bool = False, full: bool = False,
    ):
        row = _active_document(conn, document_id)
        if full:
            return document_from_plain_data(_assemble(conn, row))
        return document_from_plain_data(_slice(conn, row, block_ids, children=children))

    def read_document_context(self, document_id: str, choose_blocks, *, relations: bool = False):
        """Select neighboring blocks from structure before hydrating the requested sources."""
        with self.connection(reuse=True) as conn:
            conn.execute("BEGIN")
            _header(conn)
            row = _active_document(conn, document_id)
            envelope, _ = _decoded(row["envelope"])
            for kind in ("document_blocks", "relations") if relations else ("document_blocks",):
                envelope[kind] = [
                    _decoded(part[0]) for part in conn.execute(
                        "SELECT payload FROM packed_fragments WHERE document_id=? AND revision=? "
                        "AND kind=? ORDER BY ordinal", (document_id, row["revision"], kind),
                    )
                ]
            structure = document_from_plain_data(envelope)
            selection = choose_blocks(structure)
            if selection:
                materialized = document_from_plain_data(_slice(conn, row, list(selection), children=False))
                structure.pages = materialized.pages
                structure.tables = materialized.tables
            return structure

    def read_asset(self, document_id: str, path: str) -> bytes:
        with self.connection() as conn:
            conn.execute("BEGIN")
            row = _active_document(conn, document_id)
            found = conn.execute(
                "SELECT content FROM packed_assets JOIN packed_blobs USING(digest) "
                "WHERE document_id=? AND revision=? AND path=?",
                (document_id, row["revision"], path),
            ).fetchone()
            if found is None:
                raise CollectionStoreError("COLLECTION_ASSET_MISSING", "Asset not available in this Collection")
            return found[0]

    def read_original(self, document_id: str) -> bytes:
        with self.connection() as conn:
            conn.execute("BEGIN")
            row = _active_document(conn, document_id)
            original = _original_blob(conn, row)
            if original is None:
                raise CollectionStoreError("COLLECTION_ASSET_MISSING", "Original file not included in the Collection")
            return original["content"]

    def document_evidence(self, document_id: str):
        from documa.pipeline.evidence import observe_packed_document_evidence

        with self.connection() as conn:
            conn.execute("BEGIN")
            _header(conn)
            row = _active_document(conn, document_id)
            document = document_from_plain_data(_assemble(conn, row))
            source = _original_blob(conn, row)
            return document, observe_packed_document_evidence(
                document, document_id, f"sha256:{source['digest']}" if source is not None else None,
            )

    def list_documents(self) -> dict[str, Any]:
        with self.connection() as conn:
            conn.execute("BEGIN")
            _header(conn)
            documents = [
                {**_decoded(row["entry"]), "status": row["status"]}
                for row in conn.execute(
                    "SELECT entry,status FROM packed_documents WHERE status='active' ORDER BY document_id"
                )
            ]
            return {"status": "ok", "document_count": len(documents), "documents": documents}

    def retire_office_formulas(self, source: Path, expected_generation: int, variant: str) -> int:
        """Do not expose old formula hits while rebuilding a cached-only view."""
        from documa.collections.registry import compute_content_hash

        digest = compute_content_hash(source)
        path = source.resolve().as_posix()
        with self._write(expected_generation) as (conn, header):
            entries = conn.execute("SELECT document_id,entry FROM packed_documents WHERE status='active'").fetchall()
            previous = []
            for row in entries:
                entry = _decoded(row["entry"])
                same_source = entry.get("content_hash") == digest or entry.get("source_path") == path
                if same_source and entry.get("office_variant") != variant:
                    previous.append(row["document_id"])
            for identifier in previous:
                _retire_document(conn, header["collection_id"], identifier, "superseded")
            return _advance(conn, header) if previous else expected_generation

    def put_document(
        self, entry: dict[str, Any], payload: dict[str, Any], expected_generation: int | None = None,
        *, assets: dict[str, bytes] | None = None, source_bytes: bytes | None = None,
        routing_path: Path | None = None,
    ) -> dict[str, Any]:
        if self.read_only:
            raise CollectionStoreError("COLLECTION_READ_ONLY", "Open the Collection for writing explicitly")
        observed = self.inspect()
        if expected_generation is None:
            expected_generation = observed["generation"]
        identifier = entry["document_id"]
        prepared = _prepare_index(observed["collection_id"], entry, payload)
        fragments = fragment_ir(payload)
        digest = semantic_digest(payload)
        if source_bytes is not None and hashlib.sha256(source_bytes).hexdigest() != entry.get("content_hash"):
            raise CollectionStoreError("COLLECTION_SOURCE_CHANGED", "Original source digest does not match the document")
        with self._write(expected_generation) as (conn, header):
            existing = conn.execute(
                "SELECT ir_digest FROM packed_documents WHERE document_id=? AND status='active'", (identifier,),
            ).fetchone()
            if existing is not None and existing["ir_digest"] == digest:
                return {"status": "ok", "document_id": identifier, "generation": header["generation"], "updated": False}
            entries = conn.execute("SELECT document_id,entry FROM packed_documents WHERE status='active'").fetchall()
            source_path = entry.get("source_path")
            superseded = [
                row["document_id"] for row in entries
                if row["document_id"] == identifier or (source_path and _decoded(row["entry"]).get("source_path") == source_path)
            ]
            for document_id in superseded:
                _retire_document(conn, header["collection_id"], document_id, "superseded")
            revision = conn.execute(
                "SELECT coalesce(max(revision),0)+1 FROM packed_documents WHERE document_id=?", (identifier,),
            ).fetchone()[0]
            _save_document(
                conn, {**entry, "status": "active"}, payload, revision, encoded=(*fragments, digest),
            )
            _write_index(conn, header["collection_id"], prepared)
            _import_routes(conn, identifier, payload, routing_path)
            for relative, data in (assets or {}).items():
                conn.execute("INSERT INTO packed_assets VALUES(?,?,?,?)",
                             (identifier, revision, relative, _save_blob(conn, data)))
            if source_bytes is not None and header["include_sources"]:
                conn.execute(
                    "UPDATE packed_documents SET source_blob=? WHERE document_id=? AND revision=?",
                    (_save_blob(conn, source_bytes), identifier, revision),
                )
            generation = _advance(conn, header)
            return {"status": "ok", "document_id": identifier, "generation": generation, "updated": True}

    def delete_document(self, document_id: str, expected_generation: int | None = None) -> dict[str, Any]:
        with self._write(expected_generation) as (conn, header):
            _active_document(conn, document_id)
            _retire_document(conn, header["collection_id"], document_id, "deleted")
            generation = _advance(conn, header)
            return {"status": "ok", "document_id": document_id, "generation": generation, "deleted": True}

    @contextmanager
    def _write(self, expected_generation: int | None):
        with self.connection(write=True) as conn:
            try:
                with conn:
                    conn.execute("BEGIN IMMEDIATE")
                    header = _header(conn)
                    if expected_generation is not None and expected_generation != header["generation"]:
                        raise CollectionStoreError("COLLECTION_SOURCE_CHANGED", "Collection changed before commit")
                    yield conn, header
            except sqlite3.OperationalError as exc:
                if "locked" in str(exc) or "busy" in str(exc):
                    raise CollectionStoreError("COLLECTION_WRITE_BUSY", str(exc)) from exc
                raise


def _active_document(conn: sqlite3.Connection, document_id: str) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM packed_documents WHERE document_id=? AND status='active'", (document_id,),
    ).fetchone()
    if row is None:
        raise CollectionStoreError("DOCUMENT_ID_NOT_FOUND", f"Unknown document: {document_id}")
    return row


def _original_blob(conn: sqlite3.Connection, row: sqlite3.Row) -> sqlite3.Row | None:
    original = conn.execute(
        "SELECT digest, content FROM packed_blobs WHERE digest=?", (row["source_blob"],),
    ).fetchone()
    if row["source_blob"] is not None and (
        original is None or hashlib.sha256(original["content"]).hexdigest() != original["digest"]
    ):
        raise CollectionStoreError("COLLECTION_IR_CORRUPTED", "Original file checksum failed")
    return original


def _assemble(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    parts = conn.execute(
        "SELECT kind, owner, ordinal, identity, payload FROM packed_fragments WHERE document_id=? AND revision=?",
        (row["document_id"], row["revision"]),
    )
    doc = assemble_ir(row["envelope"], (IRFragment(*part) for part in parts))
    if semantic_digest(doc) != row["ir_digest"]:
        raise CollectionStoreError("COLLECTION_IR_CORRUPTED", f"IR digest mismatch: {row['document_id']}")
    return doc


def _lookup(conn: sqlite3.Connection, row: sqlite3.Row, kind: str, keys: set[str]) -> list[sqlite3.Row]:
    if not keys:
        return []
    params = sorted(keys)
    parts = []
    for start in range(0, len(params), 400):
        batch = params[start : start + 400]
        placeholders = ", ".join("?" for _ in batch)
        parts.extend(conn.execute(
            f"SELECT owner, ordinal, identity, payload FROM packed_fragments INDEXED BY packed_fragment_identity "
            f"WHERE document_id=? AND revision=? AND kind=? AND identity IN ({placeholders}) "
            "ORDER BY owner, ordinal",
            (row["document_id"], row["revision"], kind, *batch),
        ))
    return parts


def _slice(
    conn: sqlite3.Connection, row: sqlite3.Row, block_ids: list[str], *, children: bool,
) -> dict[str, Any]:
    document, _ = _decoded(row["envelope"])
    prefix = f"db_{document['id']}_"
    requested = set(block_ids)
    pending = requested | {prefix + block for block in requested if not block.startswith(prefix)}
    selected: dict[str, tuple[int, dict[str, Any]]] = {}
    seen = set()
    source_ids = set(requested)
    while pending:
        seen.update(pending)
        parts = _lookup(conn, row, "document_blocks", pending)
        pending = set()
        for part in parts:
            key = part["identity"]
            if key in selected:
                raise CollectionStoreError("COLLECTION_IR_CORRUPTED", f"Ambiguous block ID: {key}")
            block = _decoded(part["payload"])
            selected[key] = (part["ordinal"], block)
            # Ancestors supply paths only. Their potentially large source
            # spans are not needed to read the selected block's text.
            if key in requested or (key.startswith(prefix) and key[len(prefix):] in requested) or children:
                source_ids.update(block.get("source_block_ids") or ())
            if block.get("parent_id"):
                pending.add(block["parent_id"])
            if children and (key in requested or (key.startswith(prefix) and key[len(prefix):] in requested)):
                pending.update(block.get("child_ids") or ())
                requested.update(block.get("child_ids") or ())
        pending.difference_update(seen)
    document["document_blocks"] = [block for _, block in sorted(selected.values())]
    source_rows = _lookup(conn, row, "page_blocks", source_ids)
    by_page: dict[int, list[dict[str, Any]]] = {}
    for part in source_rows:
        by_page.setdefault(part["owner"], []).append(_decoded(part["payload"]))
    pages = []
    for ordinal in sorted(by_page):
        found = conn.execute(
            "SELECT payload FROM packed_fragments WHERE document_id=? AND revision=? "
            "AND kind='pages' AND owner=-1 AND ordinal=?",
            (row["document_id"], row["revision"], ordinal),
        ).fetchone()
        page, _ = _decoded(found[0])
        page["blocks"] = by_page[ordinal]
        pages.append(page)
    document["pages"] = pages
    document["tables"] = [
        _decoded(part[0])
        for part in conn.execute(
            "SELECT payload FROM packed_table_lookup JOIN packed_fragments AS part "
            "USING(document_id,revision,kind,owner,ordinal) "
            "WHERE document_id=? AND revision=? AND source_block_id IN ("
            + ", ".join("?" for _ in source_ids) + ")",
            (row["document_id"], row["revision"], *sorted(source_ids)),
        )
    ] if source_ids else []
    return document


def _file_version(path: Path) -> tuple[int, int, int, int, int]:
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _inside(root: Path, path: Path) -> Path:
    resolved = path.resolve()
    if not resolved.is_relative_to(root):
        raise CollectionStoreError("COLLECTION_SOURCE_UNSAFE", f"Source outside selected root: {path}")
    return resolved


def _publish(source: Path, destination: Path) -> None:
    try:
        if os.name == "nt":
            os.rename(source, destination)
        else:
            os.link(source, destination)
            source.unlink()
    except FileExistsError as exc:
        raise CollectionStoreError("COLLECTION_DESTINATION_EXISTS", f"Destination exists: {destination}") from exc


def _checked(conn: sqlite3.Connection) -> None:
    if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok" or conn.execute("PRAGMA foreign_key_check").fetchone():
        raise CollectionStoreError("COLLECTION_FILE_INVALID", "SQLite integrity or foreign key check failed")


def _save_blob(conn: sqlite3.Connection, value: bytes) -> str:
    digest = hashlib.sha256(value).hexdigest()
    conn.execute("INSERT OR IGNORE INTO packed_blobs VALUES(?,?)", (digest, value))
    return digest


def _save_document(
    conn: sqlite3.Connection, entry: dict[str, Any], doc: dict[str, Any] | None, revision: int = 1,
    *, encoded: tuple[bytes, list[IRFragment], str] | None = None,
) -> str | None:
    if encoded is not None:
        envelope, parts, digest = encoded
    else:
        envelope, parts = fragment_ir(doc) if doc is not None else (None, [])
        digest = semantic_digest(doc) if doc is not None else None
    identifier = entry["document_id"]
    conn.execute(
        "INSERT INTO packed_documents VALUES(?,?,?,?,?,?,NULL)",
        (identifier, revision, entry.get("status", "active"), encode_json(entry), envelope, digest),
    )
    conn.executemany(
        "INSERT INTO packed_fragments VALUES(?,?,?,?,?,?,?)",
        ((identifier, revision, p.kind, p.owner, p.ordinal, p.identity, p.payload) for p in parts),
    )
    if doc is not None and isinstance(doc.get("tables"), list):
        conn.executemany(
            "INSERT INTO packed_table_lookup VALUES(?,?,'tables',-1,?,?)",
            ((identifier, revision, ordinal, table["block_id"])
             for ordinal, table in enumerate(doc["tables"])
             if isinstance(table, dict) and isinstance(table.get("block_id"), str)),
        )
    return digest


def _source_entries(source: Path, collection_id: str) -> tuple[bytes, list[dict[str, Any]]]:
    registry = (source / "registry.json").read_bytes()
    entries = json.loads(registry)["documents"]
    index = source / "collection_index.sqlite3"
    if index.is_file():
        with closing(_connection(index, "ro")) as conn:
            exists = conn.execute("SELECT 1 FROM collections WHERE collection_id=?", (collection_id,)).fetchone()
            if exists or collection_id != "default":
                if not exists:
                    raise CollectionStoreError("COLLECTION_INDEX_NOT_FOUND", f"Unknown source collection: {collection_id}")
                members = {row[0] for row in conn.execute(
                    "SELECT registry_document_id FROM documents WHERE collection_id=?", (collection_id,),
                )}
                if collection_id != "default":
                    entries = [entry for entry in entries if entry["document_id"] in members]
    elif collection_id != "default":
        raise CollectionStoreError("COLLECTION_INDEX_NOT_FOUND", f"Unknown source collection: {collection_id}")
    return registry, entries


def _metadata_only(conn: sqlite3.Connection, document_id: str) -> dict[str, Any]:
    envelope, _ = _decoded(_active_document(conn, document_id)["envelope"])
    return envelope.get("metadata") or {}


def _source_topics_enabled(source: Path, collection_id: str) -> bool:
    from documa.collections import sqlite_index
    from documa.collections.topics import _state

    index = sqlite_index.index_path(source)
    if not index.is_file():
        return False
    with closing(_connection(index.resolve(), "ro")) as conn:
        state = _state(conn, collection_id)
        scope = sqlite_index._collection_row(conn, collection_id)
        return bool(state and scope and "generation" in scope.keys() and state["generation"] == scope["generation"])


def pack_collection(
    source: str | Path,
    output: str | Path,
    *,
    collection_id: str = "default",
    source_root: str | Path | None = None,
) -> dict[str, Any]:
    """Import a quiescent legacy store to a new, verified Collection."""
    source = Path(source).resolve()
    output = Path(output).absolute()
    originals = Path(source_root).resolve() if source_root is not None else None
    if output.exists() or output.is_symlink():
        raise CollectionStoreError("COLLECTION_DESTINATION_EXISTS", f"Destination exists: {output}")
    stage = output.with_name(f".{output.name}.importing")
    stage.mkdir(parents=True, exist_ok=True)
    database = stage / "collection.sqlite3"
    try:
        with FileLock(str(stage / "import.lock"), timeout=5):
            return _import_collection(source, output, database, collection_id, originals)
    except Timeout as exc:
        raise CollectionStoreError("COLLECTION_WRITE_BUSY", "An import is already using this destination") from exc


def _import_collection(
    source: Path, output: Path, database: Path, collection_id: str, source_root: Path | None,
) -> dict[str, Any]:
    from documa.collections import sqlite_index
    from documa.collections.topics import refresh_collection_topics

    registry, entries = _source_entries(source, collection_id)
    topics_enabled = _source_topics_enabled(source, collection_id)
    files: dict[str, Path] = {}
    versions: dict[Path, tuple[int, int, int, int, int]] = {}
    declared_assets: dict[str, list[Path]] = {}
    original_files = {}
    for entry in entries:
        identifier = entry["document_id"]
        relative = Path(entry["ir_path"])
        if relative.is_absolute():
            raise CollectionStoreError("COLLECTION_SOURCE_UNSAFE", f"Expected a relative IR path: {relative}")
        ir = _inside(source, source / relative)
        if not ir.is_file():
            if entry.get("status", "active") == "active":
                raise CollectionStoreError("COLLECTION_SOURCE_MISSING", f"Missing IR: {identifier}")
            continue
        files[identifier] = ir
        versions[ir] = _file_version(ir)
        if ir.with_name("documa.search.idx").is_file():
            route_path = _inside(ir.parent, ir.with_name("documa.search.idx"))
            versions[route_path] = _file_version(route_path)
        assets = [p for p in sorted((ir.parent / "assets").rglob("*")) if p.is_file()]
        declared_assets[identifier] = assets
        for asset in assets:
            _inside(ir.parent, asset)
            versions[asset] = _file_version(asset)
        if source_root is not None and entry.get("source_path"):
            path = Path(entry["source_path"])
            path = _inside(source_root, path if path.is_absolute() else source_root / path)
            if path.is_file():
                original_files[identifier] = path
                versions[path] = _file_version(path)
    manifest = hashlib.sha256(registry + encode_json(
        [collection_id, str(source_root), topics_enabled, sorted((str(p), version) for p, version in versions.items())],
    )).hexdigest()
    with closing(sqlite3.connect(database)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        if conn.execute("PRAGMA application_id").fetchone()[0] == 0:
            conn.execute("PRAGMA journal_mode=DELETE")
            conn.executescript(_SCHEMA)
            sqlite_index._init_schema(conn, wal=False)
            with conn:
                conn.execute(f"PRAGMA application_id={_APPLICATION_ID}")
                conn.execute(f"PRAGMA user_version={_FORMAT_VERSION}")
                conn.execute(
                    "INSERT INTO packed_header(singleton,uuid,collection_id,generation,state,source_manifest,include_sources) "
                    "VALUES(1,?,?,0,'staging',?,?)",
                    (uuid4().hex, collection_id, manifest, int(source_root is not None)),
                )
                conn.execute("INSERT INTO packed_secrets VALUES('continuation',?)", (secrets.token_bytes(32),))
                _publish_search_generation(conn, collection_id, uuid4().hex)
        header = _header(conn, ready=False)
        if header["source_manifest"] != manifest:
            raise CollectionStoreError("COLLECTION_SOURCE_CHANGED", "Source changed since staging began")
        for entry in entries:
            identifier = entry["document_id"]
            if conn.execute("SELECT 1 FROM packed_documents WHERE document_id=?", (identifier,)).fetchone():
                continue
            with conn:
                ir = files.get(identifier)
                doc = json.loads(ir.read_bytes()) if ir is not None else None
                _save_document(conn, entry, doc)
                if doc is not None and entry.get("status", "active") == "active":
                    _index_document(conn, collection_id, entry, doc)
                    _import_routes(conn, identifier, doc, ir.with_name("documa.search.idx"))
                for asset in declared_assets.get(identifier, []):
                    asset_id = _save_blob(conn, asset.read_bytes())
                    conn.execute(
                        "INSERT INTO packed_assets VALUES(?,1,?,?)",
                        (identifier, asset.relative_to(ir.parent).as_posix(), asset_id),
                    )
                if identifier in original_files:
                    data = original_files[identifier].read_bytes()
                    source_digest = hashlib.sha256(data).hexdigest()
                    if entry.get("content_hash") and entry["content_hash"] != source_digest:
                        raise CollectionStoreError("COLLECTION_SOURCE_CHANGED", f"Source content changed: {identifier}")
                    conn.execute(
                        "UPDATE packed_documents SET source_blob=? WHERE document_id=? AND revision=1",
                        (_save_blob(conn, data), identifier),
                    )
        for row in conn.execute("SELECT * FROM packed_documents WHERE envelope IS NOT NULL"):
            _assemble(conn, row)
        current_registry, current_entries = _source_entries(source, collection_id)
        if (
            current_registry != registry or current_entries != entries
            or _source_topics_enabled(source, collection_id) != topics_enabled
            or any(_file_version(path) != version for path, version in versions.items())
        ):
            raise CollectionStoreError("COLLECTION_SOURCE_CHANGED", "Source changed during the import")
        _checked(conn)
        with conn:
            if topics_enabled:
                refresh_collection_topics(
                    conn, source, collection_id, enabled=True, source_metadata=lambda doc: _metadata_only(conn, doc),
                )
            # The resumable import commits each document separately. Merge
            # its small FTS segments before publishing the read-ready file.
            conn.execute("INSERT INTO blocks_fts(blocks_fts) VALUES('optimize')")
            conn.execute("INSERT INTO packed_trigrams(packed_trigrams) VALUES('optimize')")
            conn.execute("UPDATE packed_header SET state='ready', generation=1")
    _publish(database, output)
    return CollectionStore.open(output).inspect()


def _prepare_index(collection_id: str, entry: dict, doc: dict):
    from documa.collections import sqlite_index

    now = datetime.now(timezone.utc).isoformat()
    packed_entry = {**entry, "ir_path": ""}
    document = document_from_plain_data(doc)
    prepared = sqlite_index._record_rows(Path("."), collection_id, packed_entry, now, document=document)
    records = []
    for block, record in zip(document.document_blocks, prepared[0], strict=True):
        body = record["body"]
        text = " ".join((*searchable_fields(block).values(), body)).casefold().replace("\0", "\ufffd")
        rating_text = " ".join(part for part in (block.title, block.text_preview, body) if part)
        records.append((entry["document_id"], block.id, len(body), f"{stable_simhash(rating_text):016x}", text))
    return now, packed_entry, prepared, records


def _write_index(conn: sqlite3.Connection, collection_id: str, data) -> None:
    from documa.collections import sqlite_index

    now, packed_entry, prepared, records = data
    sqlite_index._insert_document_rows(conn, Path("."), collection_id, packed_entry, now, prepared=prepared)
    for record in records:
        cursor = conn.execute(
            "INSERT INTO packed_block_search(document_id,block_id,characters,fingerprint,text) VALUES(?,?,?,?,?)",
            record,
        )
        conn.execute("INSERT INTO packed_trigrams(rowid,text) VALUES(?,?)", (cursor.lastrowid, record[-1]))


def _index_document(conn: sqlite3.Connection, collection_id: str, entry: dict, doc: dict) -> None:
    _write_index(conn, collection_id, _prepare_index(collection_id, entry, doc))


def _import_routes(conn: sqlite3.Connection, document_id: str, payload: dict, path: Path | None) -> None:
    if path is None or not path.is_file():
        return
    try:
        with closing(_connection(path.resolve(), "ro")) as source:
            if (source.execute("PRAGMA application_id").fetchone()[0] != _ROUTE_ID
                    or source.execute("PRAGMA user_version").fetchone()[0] != SEARCH_INDEX_VERSION):
                return
            metadata = dict(source.execute("SELECT key,value FROM metadata"))
            if metadata.get("source_digest") != source_digest(document_from_plain_data(payload)):
                return
            routes = [dict(row) for row in source.execute("SELECT * FROM routes")]
            vector_version_matches = metadata.get("ann_vector_version") == hnsw.VECTOR_VERSION
            vectors, edges = {}, {}
            if vector_version_matches:
                vectors = {key: value.hex() for key, value in source.execute("SELECT block_id,vector FROM route_ann_nodes")}
                for parent, level, neighbor in source.execute(
                    "SELECT block_id,level,neighbor_id FROM route_ann_edges ORDER BY neighbor_id"
                ):
                    edges.setdefault(parent, {}).setdefault(str(level), []).append(neighbor)
            graph = [routes, metadata.get("ann_entry_block_id") if vector_version_matches else None,
                     int(metadata.get("ann_max_level", 0)), vectors, edges]
            conn.execute("INSERT INTO packed_routes VALUES(?,?)", (document_id, encode_json(graph)))
    except (OSError, TypeError, ValueError, sqlite3.Error):
        # The routing projection is disposable and does not validate the IR.
        return


def _retire_document(conn: sqlite3.Connection, collection_id: str, document_id: str, state: str) -> None:
    from documa.collections.sqlite_index import _delete_document_rows

    conn.execute("UPDATE packed_documents SET status=? WHERE document_id=? AND status='active'", (state, document_id))
    conn.execute(
        "INSERT INTO packed_trigrams(packed_trigrams,rowid,text) "
        "SELECT 'delete',rowid,text FROM packed_block_search WHERE document_id=?", (document_id,),
    )
    conn.execute("DELETE FROM packed_block_search WHERE document_id=?", (document_id,))
    conn.execute("DELETE FROM packed_routes WHERE document_id=?", (document_id,))
    _delete_document_rows(conn, collection_id, document_id)


def _advance_header(conn: sqlite3.Connection, header: sqlite3.Row) -> int:
    generation = header["generation"] + 1
    identity = uuid4().hex if header["fork_pending"] else header["uuid"]
    conn.execute(
        "UPDATE packed_header SET generation=?, uuid=?, fork_pending=0 WHERE singleton=1",
        (generation, identity),
    )
    return generation


def _advance(conn: sqlite3.Connection, header: sqlite3.Row) -> int:
    generation = _advance_header(conn, header)
    _publish_search_generation(conn, header["collection_id"], uuid4().hex)
    return generation


def _publish_search_generation(conn: sqlite3.Connection, collection_id: str, generation: str) -> None:
    from documa.collections.sqlite_index import INDEX_VERSION

    now = datetime.now(timezone.utc).isoformat()
    conn.execute(
        "INSERT INTO collections(collection_id,index_version,created_at,updated_at,generation,filter_lookup_generation) "
        "VALUES(?,?,?,?,?,?) ON CONFLICT(collection_id) DO UPDATE SET "
        "updated_at=excluded.updated_at,generation=excluded.generation,filter_lookup_generation=excluded.filter_lookup_generation",
        (collection_id, INDEX_VERSION, now, now, generation, generation),
    )
