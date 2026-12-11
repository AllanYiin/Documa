"""Build and query opt-in exact-vector snapshots of a Documa collection."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
from contextlib import closing, nullcontext
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
from threading import RLock
from typing import Any, Protocol

from filelock import FileLock, Timeout

from documa.core.search_filters import BlockMetadata, SearchFilters
from documa.search.retrievers import (
    FilteredLocalRetriever, RetrievalCandidate, RetrievalRequest, RetrieverUnavailable,
)

_DB_NAME = "collection_vectors.sqlite3"
_SCHEMA = """
CREATE TABLE IF NOT EXISTS vector_snapshots (
    collection_id TEXT NOT NULL, model TEXT NOT NULL, generation TEXT NOT NULL,
    dimensions INTEGER NOT NULL, PRIMARY KEY (collection_id, model)
);
CREATE TABLE IF NOT EXISTS vector_blocks (
    collection_id TEXT NOT NULL, model TEXT NOT NULL, document_id TEXT NOT NULL,
    block_id TEXT NOT NULL, segment INTEGER NOT NULL, source_id TEXT NOT NULL,
    input_hash TEXT NOT NULL, filters TEXT NOT NULL, vector BLOB NOT NULL,
    PRIMARY KEY (collection_id, model, document_id, block_id, segment)
) WITHOUT ROWID;
"""


class LocalEncoder(Protocol):
    signature: str
    dimensions: int

    def segment(self, heading: str, body: str) -> list[str]: ...

    def encode_query(self, query: str) -> Any: ...

    def encode_passages(self, passages: list[str]) -> Any: ...


@dataclass(slots=True)
class _VectorSnapshot:
    collection_id: str
    generation: str
    artifact_version: tuple[int, int, int, int]
    references: list[tuple[str, str, str]]
    matrix: Any
    confidence: Any
    document_rows: dict[str, slice]
    metadata_rows: dict[BlockMetadata, Any]

    def eligible(self, document_ids: tuple[str, ...], filters: SearchFilters | None):
        import numpy as np

        if not document_ids and filters is None:
            return None
        size = len(self.references)
        selected = np.ones(size, dtype=bool)
        if document_ids:
            selected[:] = False
            for document_id in document_ids:
                indices = self.document_rows.get(document_id)
                if indices is not None:
                    selected[indices] = True
        if filters is not None:
            if filters.min_confidence is not None:
                selected &= self.confidence >= filters.min_confidence
            grouped = replace(filters, min_confidence=None)
            if grouped != SearchFilters():
                allowed = np.zeros(size, dtype=bool)
                for metadata, indices in self.metadata_rows.items():
                    if grouped.matches(metadata):
                        allowed[indices] = True
                selected &= allowed
        return np.flatnonzero(selected)


def _score_subset(matrix, query, indices):
    import numpy as np

    if indices is None:
        return matrix @ query
    if indices[-1] - indices[0] + 1 == len(indices):
        return matrix[indices[0] : indices[-1] + 1] @ query
    scores = np.empty(len(indices), dtype=np.float32)
    for start in range(0, len(indices), 4096):
        stop = min(len(indices), start + 4096)
        scores[start:stop] = matrix[indices[start:stop]] @ query
    return scores


def _best_blocks(scores, references, indices, limit: int) -> list[tuple[str, str, str]]:
    import numpy as np

    size = len(scores)
    shortlist = min(size, max(0, limit))
    while shortlist:
        threshold = np.partition(scores, size - shortlist)[size - shortlist]
        contenders = np.flatnonzero(scores >= threshold)
        ordered = contenders[np.argsort(-scores[contenders], kind="stable")]
        seen = set()
        ranked = []
        for hit in ordered:
            document, block, source = references[hit if indices is None else indices[hit]]
            key = (document, block)
            if key not in seen:
                seen.add(key)
                ranked.append((document, block, source))
                if len(ranked) == limit:
                    return ranked
        if shortlist == size:
            return ranked
        shortlist = min(size, shortlist * 2)
    return []


def _readonly(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)


def _initialize_vector_store(conn: sqlite3.Connection) -> None:
    # A 384-dimensional float32 vector and its metadata fit on an 8 KiB
    # index leaf without the overflow page needed by the default page size.
    conn.execute("PRAGMA page_size=8192")
    conn.executescript(_SCHEMA)


def _lexical_blocks(store: Path, collection: str):
    from documa.collections import sqlite_index
    from documa.collections.collection_store import _header

    packed = store.is_file()
    before = None if packed else sqlite_index.collection_snapshot(store, collection)
    if before is None and not packed:
        raise ValueError("Build the collection index before building vectors")
    active = {} if packed else sqlite_index._active_registry_entry_map(store)
    with closing(_readonly(store if packed else sqlite_index.index_path(store))) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("BEGIN")
        header = _header(conn) if packed else None
        index = sqlite_index._collection_row(conn, collection)
        if index is None or index["index_version"] != sqlite_index.INDEX_VERSION:
            raise ValueError("Rebuild the collection index before building vectors")
        rows = conn.execute(
            """
            SELECT blocks.registry_document_id, blocks.block_id, blocks.ir_document_id,
                   blocks.block_type, blocks.title, blocks.heading_path_json, blocks.body,
                   documents.content_hash, filter.physical_pages_json, filter.doc_region,
                   filter.confidence, filter.languages_json, filter.ocr
            FROM blocks JOIN documents USING (collection_id, registry_document_id)
            JOIN block_filter_metadata AS filter ON filter.source_rowid = blocks.rowid
            WHERE blocks.collection_id = ?
            ORDER BY blocks.registry_document_id, blocks.block_id
            """,
            (collection,),
        ).fetchall()
        if header is not None:
            return (index["generation"], header["uuid"]), rows
    if sqlite_index.collection_snapshot(store, collection) != before or any(
        (entry := active.get(row["registry_document_id"])) is None
        or entry.get("content_hash") != row["content_hash"]
        for row in rows
    ):
        raise ValueError("The collection changed or its index needs rebuilding")
    return before, rows


def _encoded_passages(encoder: LocalEncoder, texts: list[str]):
    import numpy as np

    for start in range(0, len(texts), 16):
        batch = texts[start : start + 16]
        matrix = np.asarray(encoder.encode_passages(batch), dtype="<f4")
        if matrix.shape != (len(batch), encoder.dimensions) or not np.isfinite(matrix).all():
            raise ValueError("The embedding model returned invalid passage vectors")
        yield from (row.tobytes() for row in matrix)


class ExactVectorRetriever(FilteredLocalRetriever):
    """Persist searchable vectors and rank a scoped snapshot on the local CPU."""

    def __init__(self, store: Path, encoder: LocalEncoder):
        self.store = store.resolve()
        self.encoder = encoder
        self._packed = self.store.is_file()
        self._path = self.store if self._packed else self.store / _DB_NAME
        self._lock = RLock()
        self._cached: _VectorSnapshot | None = None

    def build(self, collection_id: str = "default") -> dict[str, Any]:
        from documa.collections.sqlite_index import collection_snapshot
        from documa.collections.collection_store import CollectionStore

        guard = nullcontext() if self._packed else FileLock(str(self._path) + ".lock", timeout=5)
        with guard:
            if self._packed:
                metadata = CollectionStore.open(self.store).inspect()
                if collection_id == "default":
                    collection_id = metadata["collection_id"]
            version, blocks = _lexical_blocks(self.store, collection_id)
            scope = (collection_id, self.encoder.signature)
            with closing(sqlite3.connect(self._path)) as conn:
                _initialize_vector_store(conn)
                stored = {
                    (document, block, segment): (source, digest, filters)
                    for document, block, segment, source, digest, filters in conn.execute(
                        "SELECT document_id, block_id, segment, source_id, input_hash, filters "
                        "FROM vector_blocks WHERE collection_id=? AND model=?", scope,
                    )
                }
                records, new_texts, metadata_changes = {}, [], []
                for row in blocks:
                    body = row["body"] or ""
                    if not body.strip() or row["block_type"] in {"document", "section", "toc", "metadata"}:
                        continue
                    heading = " > ".join(json.loads(row["heading_path_json"]))
                    filters = json.dumps({
                        "pages": json.loads(row["physical_pages_json"]),
                        "block_type": row["block_type"],
                        "doc_region": row["doc_region"],
                        "confidence": row["confidence"],
                        "languages": json.loads(row["languages_json"]),
                        "ocr": None if row["ocr"] is None else bool(row["ocr"]),
                    }, ensure_ascii=False, separators=(",", ":"))
                    for ordinal, passage in enumerate(self.encoder.segment(heading, body)):
                        key = (row["registry_document_id"], row["block_id"], ordinal)
                        content = (row["ir_document_id"], sha256(passage.encode("utf-8")).hexdigest(), filters)
                        records[key] = content
                        existing = stored.get(key)
                        if existing is None or existing[1] != content[1]:
                            new_texts.append((key, passage))
                        elif existing != content:
                            metadata_changes.append((*content, *scope, *key))
                embedded = list(_encoded_passages(self.encoder, [text for _, text in new_texts]))
                if not self._packed and collection_snapshot(self.store, collection_id) != version:
                    raise ValueError("The collection changed during vector construction; retry the build")
                with conn:
                    if self._packed:
                        conn.execute("BEGIN IMMEDIATE")
                        generation = conn.execute(
                            "SELECT generation FROM collections WHERE collection_id=?", (collection_id,)
                        ).fetchone()
                        identity = conn.execute("SELECT uuid FROM packed_header").fetchone()
                        if generation is None or identity is None or (generation[0], identity[0]) != version:
                            raise ValueError("The Collection changed before committing its vectors")
                    conn.executemany(
                        "DELETE FROM vector_blocks WHERE collection_id=? AND model=? "
                        "AND document_id=? AND block_id=? AND segment=?",
                        ((*scope, *key) for key in stored.keys() - records.keys()),
                    )
                    conn.executemany(
                        "INSERT OR REPLACE INTO vector_blocks VALUES(?,?,?,?,?,?,?,?,?)",
                        ((*scope, *key, *records[key], vector)
                         for (key, _), vector in zip(new_texts, embedded, strict=True)),
                    )
                    conn.executemany(
                        "UPDATE vector_blocks SET source_id=?, input_hash=?, filters=? WHERE collection_id=? "
                        "AND model=? AND document_id=? AND block_id=? AND segment=?", metadata_changes,
                    )
                    conn.execute(
                        "INSERT OR REPLACE INTO vector_snapshots VALUES(?,?,?,?)",
                        (*scope, version[0], self.encoder.dimensions),
                    )
            with self._lock:
                self._cached = None
        return {
            "status": "ok", "collection_id": collection_id, "generation": version[0],
            "model": self.encoder.signature, "dimensions": self.encoder.dimensions,
            "vectors": len(records), "computed": len(new_texts), "removed": len(stored.keys() - records.keys()),
        }

    def _snapshot(self, collection_id: str, generation: str) -> _VectorSnapshot | None:
        import numpy as np

        with self._lock:
            try:
                stat = self._path.stat()
            except FileNotFoundError:
                return None
            artifact_version = (stat.st_ino, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size)
            cached = self._cached
            if (
                cached and (cached.collection_id, cached.generation) == (collection_id, generation)
                and cached.artifact_version == artifact_version
            ):
                return cached
            scope = (collection_id, self.encoder.signature)
            with closing(_readonly(self._path)) as conn:
                conn.execute("BEGIN")
                if self._packed and not conn.execute(
                    "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='vector_snapshots'"
                ).fetchone():
                    return None
                index = conn.execute(
                    "SELECT generation, dimensions FROM vector_snapshots WHERE collection_id=? AND model=?", scope,
                ).fetchone()
                if index != (generation, self.encoder.dimensions):
                    return None
                rows = conn.execute(
                    "SELECT document_id, block_id, source_id, filters, vector FROM vector_blocks "
                    "WHERE collection_id=? AND model=? ORDER BY document_id, block_id, segment", scope,
                ).fetchall()
            references = []
            confidence = np.full(len(rows), np.nan, dtype=np.float64)
            document_rows = {}
            metadata_groups: dict[BlockMetadata, list[int]] = {}
            for number, (doc, block, source, filters, _) in enumerate(rows):
                references.append((doc, block, source))
                existing = document_rows.get(doc)
                document_rows[doc] = slice(number if existing is None else existing.start, number + 1)
                payload = json.loads(filters)
                if payload["confidence"] is not None:
                    confidence[number] = payload["confidence"]
                payload.update(confidence=None, pages=tuple(payload["pages"]), languages=tuple(payload["languages"]))
                metadata_groups.setdefault(BlockMetadata(**payload), []).append(number)
            dimensions = self.encoder.dimensions
            matrix = np.frombuffer(b"".join(row[-1] for row in rows), dtype="<f4").reshape(len(rows), dimensions)
            if not np.isfinite(matrix).all():
                raise ValueError("The vector snapshot contains invalid values")
            self._cached = _VectorSnapshot(
                collection_id, generation, artifact_version, references, matrix, confidence, document_rows,
                {metadata: np.asarray(ids, dtype=np.intp) for metadata, ids in metadata_groups.items()},
            )
            return self._cached

    def retrieve(self, request: RetrievalRequest):
        return self.retrieve_filtered(request, None)

    def retrieve_filtered(self, request: RetrievalRequest, filters: SearchFilters | None):
        import numpy as np

        snapshot = self._snapshot(request.collection_id, request.generation)
        if snapshot is None:
            raise RetrieverUnavailable("No current vector snapshot")
        if not snapshot.references:
            return
        indices = snapshot.eligible(request.document_ids, filters)
        if indices is not None and len(indices) == 0:
            return
        query = np.asarray(self.encoder.encode_query(request.query), dtype="<f4")
        if query.shape != (self.encoder.dimensions,) or not np.isfinite(query).all():
            raise ValueError("The embedding model returned an invalid query vector")
        scores = _score_subset(snapshot.matrix, query, indices)
        for document, block, source in _best_blocks(scores, snapshot.references, indices, request.limit):
            yield RetrievalCandidate(document, block, request.generation, source)


def configured_e5_retriever() -> ExactVectorRetriever:
    from documa.search.e5 import E5Encoder

    return ExactVectorRetriever(
        Path(os.environ["DOCUMA_VECTOR_STORE"]),
        E5Encoder(Path(os.environ["DOCUMA_E5_ONNX"]), Path(os.environ["DOCUMA_E5_TOKENIZER"])),
    )


def main() -> int:
    from documa.search.e5 import E5Encoder

    parser = argparse.ArgumentParser(description="Build an opt-in local vector snapshot of a Documa collection")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--store-dir", type=Path)
    source.add_argument("--store-path", type=Path)
    parser.add_argument("--collection-id", default="default")
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--tokenizer", type=Path, required=True)
    args = parser.parse_args()
    try:
        retriever = ExactVectorRetriever(args.store_path or args.store_dir, E5Encoder(args.model, args.tokenizer))
        payload = retriever.build(args.collection_id)
    except (ImportError, KeyError, OSError, RuntimeError, ValueError, Timeout, sqlite3.Error) as exc:
        payload = {"status": "error", "code": "VECTOR_BUILD_FAILED", "message": str(exc)}
    print(json.dumps(payload, ensure_ascii=False))
    return int(payload["status"] != "ok")


if __name__ == "__main__":
    raise SystemExit(main())
