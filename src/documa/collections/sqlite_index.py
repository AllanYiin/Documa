"""SQLite-backed collection index for local multi-document block search."""

from __future__ import annotations

import json
import re
import sqlite3
from uuid import uuid4
from collections import OrderedDict
from contextlib import closing, contextmanager, nullcontext
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from documa.collections import registry as registry_store
from documa.core import doc_regions, snippet_windows
from documa.core.query import parse_query
from documa.core.search_filters import (
    SearchFilterError, SearchFilters, decode_search_cursor, encode_search_cursor,
    paging_fingerprint, parse_search_filters,
)
from documa.core.serialization import document_from_plain_data
from documa.pipeline.block_tree import document_block_text
from documa.pipeline.page_refs import ensure_page_citation_map, page_citation_metadata
from documa.pipeline.search_metadata import DocumentSearchMetadata
from documa.search import retrievers

# Version 2: FTS columns store CJK text with per-character segmentation so the
# unicode61 tokenizer can match CJK sub-phrases.
# Version 3: documents rows carry block_count/page_count aggregates that feed
# grouped search rollups. Outdated indexes are reported stale by
# store_collection_health and must be rebuilt via build_collection_index.
# Version 4: heading_path no longer repeats the document root title (the
# source name, often a filesystem path) at the head of every stored path.
# Version 5: per-block predicate metadata and cursor generations.
INDEX_VERSION = "5"
DEFAULT_COLLECTION_ID = "default"
INDEX_FILENAME = "collection_index.sqlite3"

ToolPayload = dict[str, Any]

_CJK_CHAR_RE = re.compile(r"([぀-ヿ㐀-䶿一-鿿豈-﫿])")
_FTS_TERM_RE = re.compile(r"[\w぀-ヿ㐀-䶿一-鿿豈-﫿]+", re.UNICODE)


def _fts_segment(text: str) -> str:
    """Space-pad each CJK character so unicode61 indexes it as its own token.

    unicode61 treats a contiguous CJK run as one token, which makes CJK
    sub-phrase queries unmatchable. Per-character tokens plus FTS5 phrase
    queries restore substring semantics for CJK while leaving non-CJK text
    untouched.
    """
    return _CJK_CHAR_RE.sub(r" \1 ", text)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def index_path(store_dir: str | Path) -> Path:
    return Path(store_dir) / INDEX_FILENAME


def _connect(store_dir: str | Path) -> sqlite3.Connection:
    path = index_path(store_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    # Concurrent ingests serialize on the write lock instead of erroring.
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS collections (
          collection_id TEXT PRIMARY KEY,
          index_version TEXT NOT NULL,
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL,
          generation TEXT
        );
        CREATE TABLE IF NOT EXISTS documents (
          collection_id TEXT NOT NULL,
          registry_document_id TEXT NOT NULL,
          ir_document_id TEXT,
          source_name TEXT,
          source_path TEXT,
          content_hash TEXT,
          ir_path TEXT NOT NULL,
          status TEXT NOT NULL,
          updated_at TEXT NOT NULL,
          block_count INTEGER,
          page_count INTEGER,
          PRIMARY KEY (collection_id, registry_document_id)
        );
        CREATE TABLE IF NOT EXISTS blocks (
          rowid INTEGER PRIMARY KEY,
          collection_id TEXT NOT NULL,
          registry_document_id TEXT NOT NULL,
          ir_document_id TEXT,
          source_name TEXT,
          block_id TEXT NOT NULL,
          block_type TEXT,
          title TEXT,
          heading_path_json TEXT NOT NULL,
          text_preview TEXT,
          body TEXT,
          keywords_json TEXT NOT NULL,
          page_refs_json TEXT NOT NULL,
          bbox_refs_json TEXT NOT NULL,
          citation_string TEXT,
          dedupe_key TEXT,
          order_index INTEGER,
          created_at TEXT NOT NULL,
          UNIQUE (collection_id, registry_document_id, block_id)
        );
        CREATE TABLE IF NOT EXISTS block_filter_metadata (
          source_rowid INTEGER PRIMARY KEY REFERENCES blocks(rowid) ON DELETE CASCADE,
          physical_pages_json TEXT NOT NULL,
          doc_region TEXT NOT NULL,
          confidence REAL,
          languages_json TEXT NOT NULL,
          ocr INTEGER
        );
        CREATE VIRTUAL TABLE IF NOT EXISTS blocks_fts USING fts5(
          collection_id UNINDEXED,
          registry_document_id UNINDEXED,
          block_id UNINDEXED,
          title,
          heading_path,
          preview,
          body,
          keywords
        );
        """
    )
    _ensure_documents_columns(conn)
    if "generation" not in {row["name"] for row in conn.execute("PRAGMA table_info(collections)")}:
        conn.execute("ALTER TABLE collections ADD COLUMN generation TEXT")


def _ensure_documents_columns(conn: sqlite3.Connection) -> None:
    """Additively migrate pre-v3 documents tables so old indexes stay queryable.

    store_collection_health flags version-outdated indexes as stale, which
    guides a full rebuild; until then searches must not crash on missing
    aggregate columns.
    """
    existing = {row["name"] for row in conn.execute("PRAGMA table_info(documents)")}
    for column in ("block_count", "page_count"):
        if column not in existing:
            conn.execute(f"ALTER TABLE documents ADD COLUMN {column} INTEGER")


def _load_document(store: Path, entry: dict[str, Any]):
    ir_path = store / Path(PurePosixPath(entry["ir_path"]))
    payload = json.loads(ir_path.read_text(encoding="utf-8"))
    return document_from_plain_data(payload), str(ir_path)


def _block_path(block_id: str, by_id: dict[str, Any]) -> list[str]:
    path: list[str] = []
    current = by_id.get(block_id)
    while current is not None:
        # Skip the document root title (the source name): every result row
        # already carries source_name, so repeating it per path is waste.
        if current.title and getattr(current.type, "value", "") != "document":
            path.append(current.title)
        current = by_id.get(current.parent_id) if current.parent_id else None
    return list(reversed(path))


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _keywords(block: Any) -> list[str]:
    metadata = block.metadata or {}
    terms = metadata.get("search_terms") or metadata.get("keyword_terms") or []
    return [str(term) for term in terms if str(term).strip()]


def _citation_string(source_name: str, citation_meta: dict[str, Any]) -> str:
    label = str(citation_meta.get("citation_label") or "").strip()
    return f"[{source_name}, {label}]" if label else f"[{source_name}]"


def _record_rows(store: Path, collection_id: str, entry: dict[str, Any], now: str) -> tuple[list[dict[str, Any]], int]:
    """Build block rows for one registry document; also returns its page count."""
    document, _ = _load_document(store, entry)
    page_citations = ensure_page_citation_map(document)
    metadata = DocumentSearchMetadata(document)
    by_id = {block.id: block for block in document.document_blocks}
    rows = []
    for block in document.document_blocks:
        body = document_block_text(document, block)
        heading_path = _block_path(block.id, by_id)
        citation_meta = page_citation_metadata(block.page_refs, page_citations)
        keywords = _keywords(block)
        source_name = entry.get("source_name") or document.source_name
        rows.append(
            {
                "collection_id": collection_id,
                "registry_document_id": entry["document_id"],
                "ir_document_id": entry.get("ir_document_id") or document.id,
                "source_name": source_name,
                "block_id": block.id,
                "block_type": block.type.value,
                "title": block.title or "",
                "heading_path_json": _json(heading_path),
                "heading_path_text": " > ".join(heading_path),
                "text_preview": block.text_preview or "",
                "body": body,
                "keywords_json": _json(keywords),
                "keywords_text": " ".join(keywords),
                "filter_metadata": metadata.block(block),
                "page_refs_json": _json(block.page_refs),
                "bbox_refs_json": _json(block.bbox_refs),
                "citation_string": _citation_string(source_name, citation_meta),
                "dedupe_key": block.content_hash or "",
                "order_index": block.order_index,
                "created_at": now,
            }
        )
    return rows, len(document.pages)


def _active_registry_entries(store_dir: Path) -> list[dict[str, Any]]:
    registry = registry_store.load_registry(store_dir)
    if registry.get("code") == "REGISTRY_CORRUPTED":
        raise ValueError(registry.get("message", "registry is corrupted"))
    return [entry for entry in registry.get("documents", []) if entry.get("status", "active") == "active"]


# Active-entry maps cached by (registry.json path, mtime_ns, size): the key
# self-invalidates on every registry write. Cached maps are shared read-only
# state — callers must never mutate them.
_REGISTRY_MAP_CACHE: OrderedDict[tuple[str, int, int], dict[str, dict[str, Any]]] = OrderedDict()
_REGISTRY_MAP_CACHE_MAX_ENTRIES = 4


def clear_registry_entry_cache() -> None:
    """Drop cached active-entry maps (used by tests)."""
    _REGISTRY_MAP_CACHE.clear()


def _active_registry_entry_map(store_dir: Path) -> dict[str, dict[str, Any]]:
    registry_path = Path(store_dir) / "registry.json"
    try:
        stat = registry_path.stat()
    except OSError:
        # Missing registry: load_registry returns an empty default cheaply.
        return {entry["document_id"]: entry for entry in _active_registry_entries(store_dir)}
    cache_key = (str(registry_path.resolve()), stat.st_mtime_ns, stat.st_size)
    cached = _REGISTRY_MAP_CACHE.get(cache_key)
    if cached is not None:
        _REGISTRY_MAP_CACHE.move_to_end(cache_key)
        return cached
    entry_map = {entry["document_id"]: entry for entry in _active_registry_entries(store_dir)}
    _REGISTRY_MAP_CACHE[cache_key] = entry_map
    while len(_REGISTRY_MAP_CACHE) > _REGISTRY_MAP_CACHE_MAX_ENTRIES:
        _REGISTRY_MAP_CACHE.popitem(last=False)
    return entry_map


def _insert_document_rows(
    conn: sqlite3.Connection,
    store: Path,
    collection_id: str,
    entry: dict[str, Any],
    now: str,
) -> int:
    """Insert one registry document's documents/blocks/blocks_fts rows.

    Shared by the full rebuild and the incremental upsert; returns the number
    of block rows inserted.
    """
    rows, page_count = _record_rows(store, collection_id, entry, now)
    conn.execute(
        """
        INSERT INTO documents(
          collection_id, registry_document_id, ir_document_id, source_name,
          source_path, content_hash, ir_path, status, updated_at,
          block_count, page_count
        )
        VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            collection_id,
            entry["document_id"],
            entry.get("ir_document_id"),
            entry.get("source_name"),
            entry.get("source_path"),
            entry.get("content_hash"),
            entry["ir_path"],
            entry.get("status", "active"),
            now,
            len(rows),
            page_count,
        ),
    )
    for row in rows:
        cursor = conn.execute(
            """
            INSERT INTO blocks(
              collection_id, registry_document_id, ir_document_id, source_name,
              block_id, block_type, title, heading_path_json, text_preview, body,
              keywords_json, page_refs_json, bbox_refs_json, citation_string,
              dedupe_key, order_index, created_at
            )
            VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row["collection_id"],
                row["registry_document_id"],
                row["ir_document_id"],
                row["source_name"],
                row["block_id"],
                row["block_type"],
                row["title"],
                row["heading_path_json"],
                row["text_preview"],
                row["body"],
                row["keywords_json"],
                row["page_refs_json"],
                row["bbox_refs_json"],
                row["citation_string"],
                row["dedupe_key"],
                row["order_index"],
                row["created_at"],
            ),
        )
        filters = row["filter_metadata"]
        conn.execute(
            """
            INSERT INTO block_filter_metadata(
              source_rowid, physical_pages_json, doc_region, confidence, languages_json, ocr
            ) VALUES(?, ?, ?, ?, ?, ?)
            """,
            (cursor.lastrowid, _json(filters.pages), filters.doc_region, filters.confidence, _json(filters.languages), filters.ocr),
        )
        conn.execute(
            """
            INSERT INTO blocks_fts(
              rowid, collection_id, registry_document_id, block_id,
              title, heading_path, preview, body, keywords
            )
            VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                cursor.lastrowid,
                row["collection_id"],
                row["registry_document_id"],
                row["block_id"],
                _fts_segment(row["title"]),
                _fts_segment(row["heading_path_text"]),
                _fts_segment(row["text_preview"]),
                _fts_segment(row["body"]),
                _fts_segment(row["keywords_text"]),
            ),
        )
    return len(rows)


def build_collection_index(
    store_dir: str | Path = registry_store.DEFAULT_STORE_DIR,
    collection_id: str = DEFAULT_COLLECTION_ID,
    *,
    build_topics: bool | None = None,
) -> ToolPayload:
    """Rebuild the local collection index from active registry documents."""
    from documa.collections.topics import refresh_collection_topics

    store = Path(store_dir)
    now = _now_iso()
    try:
        entries = _active_registry_entries(store)
        with _connect(store) as conn:
            _init_schema(conn)
            conn.execute("DELETE FROM blocks_fts WHERE collection_id = ?", (collection_id,))
            conn.execute("DELETE FROM blocks WHERE collection_id = ?", (collection_id,))
            conn.execute("DELETE FROM documents WHERE collection_id = ?", (collection_id,))
            conn.execute(
                """
                INSERT INTO collections(collection_id, index_version, created_at, updated_at, generation)
                VALUES(?, ?, ?, ?, ?)
                ON CONFLICT(collection_id) DO UPDATE SET
                  index_version = excluded.index_version,
                  updated_at = excluded.updated_at,
                  generation = excluded.generation
                """,
                (collection_id, INDEX_VERSION, now, now, uuid4().hex),
            )

            block_count = 0
            for entry in entries:
                block_count += _insert_document_rows(conn, store, collection_id, entry, now)
            topics = refresh_collection_topics(conn, store, collection_id, enabled=build_topics)
            conn.commit()
    except (OSError, sqlite3.Error, KeyError, ValueError, json.JSONDecodeError) as exc:
        return {"status": "error", "code": "COLLECTION_INDEX_BUILD_FAILED", "message": str(exc)}

    return {
        "status": "ok",
        "collection_id": collection_id,
        "index_path": str(index_path(store)),
        "document_count": len(entries),
        "block_count": block_count,
        "index_version": INDEX_VERSION,
        **({"topics": topics} if topics is not None else {}),
    }


def _fts_phrase(unit: str) -> str | None:
    """Convert one query unit (term or quoted phrase) into an FTS5 phrase.

    CJK characters are segmented exactly like the indexed text, so a CJK unit
    becomes a multi-token phrase that matches the same character sequence.
    """
    tokens = _FTS_TERM_RE.findall(_fts_segment(unit))
    if not tokens:
        return None
    joined = " ".join(tokens).replace('"', '""')
    return f'"{joined}"'


def _query_units(query: str) -> list[str]:
    """Raw query units — double-quoted phrases first, then bare terms.

    Shared by the FTS MATCH builder and snippet centering so snippets follow
    exactly what was searched.
    """
    return list(parse_query(query).units)


def _fts_query_variants(query: str) -> tuple[str, str]:
    """Build (all_units, any_unit) FTS5 MATCH expressions from a raw query.

    Double-quoted segments stay together as single phrase units; the remaining
    text contributes one unit per term. The all-units (AND) form is the primary
    query; the any-unit (OR) form is the precision fallback.
    """
    fts_units: list[str] = []
    for unit in _query_units(query):
        fts_unit = _fts_phrase(unit)
        if fts_unit and fts_unit not in fts_units:
            fts_units.append(fts_unit)
    return " AND ".join(fts_units), " OR ".join(fts_units)


def _parse_query_groups(groups: Any) -> list[dict[str, str]]:
    """Compile literal phrase alternatives without accepting FTS operators."""
    if not isinstance(groups, list) or not 1 <= len(groups) <= 8:
        raise ValueError("Provide 1 to 8 query groups.")
    parsed = []
    for group in groups:
        if not isinstance(group, list) or not 1 <= len(group) <= 8:
            raise ValueError("Provide 1 to 8 phrase alternatives per query group.")
        phrases = {}
        for variant in group:
            if not isinstance(variant, str) or len(variant) > 160:
                raise ValueError("Query alternatives must be strings of at most 160 characters.")
            phrase = _fts_phrase(variant)
            if phrase is None:
                raise ValueError("Each query alternative must contain searchable text.")
            phrases.setdefault(phrase, variant)
        parsed.append(phrases)
    return parsed


_MATCH_FIELDS = ("title", "heading_path", "preview", "body", "keywords")
_MATCH_COLUMNS = ", ".join(
    f"highlight(blocks_fts, {index}, '[', ']') <> {field}"
    for index, field in enumerate(_MATCH_FIELDS, start=3)
)


def _explain_query_groups(
    conn: sqlite3.Connection,
    groups: list[dict[str, str]],
    rows: list[sqlite3.Row],
    results: list[dict[str, Any]],
    *,
    grouped: bool,
) -> None:
    """Use the same tokenizer and snapshot as the search to explain returned hits."""
    row_ids = {(row["registry_document_id"], row["block_id"]): row["rowid"] for row in rows}
    hits = {
        row_ids[result["registry_document_id"], hit["block_id"]]: hit
        for result in results
        for hit in (result["top_blocks"] if grouped else [result])
    }
    if not hits:
        return
    placeholders = ", ".join("?" for _ in hits)
    sql = (
        f"SELECT rowid, {_MATCH_COLUMNS} FROM blocks_fts "
        f"WHERE blocks_fts MATCH ? AND rowid IN ({placeholders})"
    )
    by_phrase = {
        phrase: {
            row[0]: [field for field, matched in zip(_MATCH_FIELDS, row[1:]) if matched]
            for row in conn.execute(sql, (phrase, *hits))
        }
        for phrase in dict.fromkeys(phrase for group in groups for phrase in group)
    }
    for row_id, hit in hits.items():
        hit["matched_groups"] = [
            [
                {"variant": variant, "fields": by_phrase[phrase][row_id]}
                for phrase, variant in group.items()
                if row_id in by_phrase[phrase]
            ]
            for group in groups
        ]


def _snippet(row: sqlite3.Row, units: list[str]) -> str:
    """Query-centered snippet: the first field containing a query unit wins.

    A fixed-prefix snippet frequently misses the match entirely, so the window
    centers on the hit (CJK ±chars / ASCII ±words); the preview prefix is only
    a fallback when no unit appears in any field.
    """
    fields = [str(row[key] or "").strip() for key in ("text_preview", "body", "title")]
    fields = [field for field in fields if field]
    if not fields:
        return ""
    for text in fields:
        for unit in units:
            hits = snippet_windows.find_hits(text, unit)
            if hits:
                start, end = hits[0]
                return snippet_windows.make_snippet(text, start, end, unit, chars=40)
    return fields[0][:240]


def _row_to_result(row: sqlite3.Row, score: float, units: list[str]) -> dict[str, Any]:
    # Lean citation-ready hit: bbox coordinates stay with the citation tools,
    # ir_document_id/dedupe_key are internal, and read_ref would repeat the
    # (registry_document_id, block_id) pair the row already carries.
    return {
        "registry_document_id": row["registry_document_id"],
        "source_name": row["source_name"],
        "block_id": row["block_id"],
        "block_type": row["block_type"],
        "heading_path": json.loads(row["heading_path_json"]),
        "score": score,
        "snippet": _snippet(row, units),
        "page_refs": json.loads(row["page_refs_json"]),
        "citation_string": row["citation_string"],
    }


def _delete_document_rows(conn: sqlite3.Connection, collection_id: str, registry_document_id: str) -> None:
    predicate = "collection_id = ? AND registry_document_id = ?"
    params = (collection_id, registry_document_id)
    conn.execute(f"DELETE FROM blocks_fts WHERE rowid IN (SELECT rowid FROM blocks WHERE {predicate})", params)
    conn.execute(f"DELETE FROM blocks WHERE {predicate}", params)
    conn.execute(f"DELETE FROM documents WHERE {predicate}", params)


def _collection_row(conn: sqlite3.Connection, collection_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM collections WHERE collection_id = ?", (collection_id,)).fetchone()


def upsert_document_index(
    store_dir: str | Path = registry_store.DEFAULT_STORE_DIR,
    entry: dict[str, Any] | None = None,
    collection_id: str = DEFAULT_COLLECTION_ID,
    *,
    force: bool = False,
) -> ToolPayload:
    """Incrementally (re)index one registry document.

    Keeps the derived index coherent after every ingest without a full
    rebuild. Skips cheaply when no index exists yet, when the index schema
    version is outdated (repair path: build_collection_index), or when the
    indexed content hash already matches the entry.
    """
    from documa.collections.topics import refresh_collection_topics

    store = Path(store_dir)
    if not entry or not entry.get("document_id"):
        return {"status": "error", "code": "REGISTRY_ENTRY_INVALID", "message": "A registry entry with document_id is required."}
    if not index_path(store).exists():
        return {"status": "skipped", "code": "COLLECTION_INDEX_NOT_FOUND", "collection_id": collection_id}
    document_id = entry["document_id"]
    now = _now_iso()
    try:
        with _connect(store) as conn:
            _init_schema(conn)
            collection = _collection_row(conn, collection_id)
            if collection is None:
                return {"status": "skipped", "code": "COLLECTION_INDEX_NOT_FOUND", "collection_id": collection_id}
            if str(collection["index_version"]) != INDEX_VERSION:
                return {
                    "status": "skipped",
                    "code": "COLLECTION_INDEX_VERSION_OUTDATED",
                    "collection_id": collection_id,
                    "index_version": collection["index_version"],
                }
            indexed = conn.execute(
                "SELECT content_hash FROM documents WHERE collection_id = ? AND registry_document_id = ?",
                (collection_id, document_id),
            ).fetchone()
            if indexed is not None and indexed["content_hash"] == entry.get("content_hash") and not force:
                return {"status": "ok", "collection_id": collection_id, "document_id": document_id, "updated": False, "reason": "content_hash_unchanged"}
            _delete_document_rows(conn, collection_id, document_id)
            block_count = _insert_document_rows(conn, store, collection_id, entry, now)
            conn.execute("UPDATE collections SET updated_at = ?, generation = ? WHERE collection_id = ?", (now, uuid4().hex, collection_id))
            refresh_collection_topics(conn, store, collection_id)
            conn.commit()
    except (OSError, sqlite3.Error, KeyError, ValueError, json.JSONDecodeError) as exc:
        return {"status": "error", "code": "COLLECTION_INDEX_UPSERT_FAILED", "message": str(exc), "document_id": document_id}
    return {"status": "ok", "collection_id": collection_id, "document_id": document_id, "updated": True, "block_count": block_count}


def remove_document_index(
    store_dir: str | Path = registry_store.DEFAULT_STORE_DIR,
    registry_document_id: str = "",
    collection_id: str = DEFAULT_COLLECTION_ID,
) -> ToolPayload:
    """Drop one document's rows from the collection index (delete/supersede)."""
    from documa.collections.topics import refresh_collection_topics

    store = Path(store_dir)
    if not registry_document_id:
        return {"status": "error", "code": "REGISTRY_ENTRY_INVALID", "message": "registry_document_id is required."}
    if not index_path(store).exists():
        return {"status": "skipped", "code": "COLLECTION_INDEX_NOT_FOUND", "collection_id": collection_id}
    now = _now_iso()
    try:
        with _connect(store) as conn:
            _init_schema(conn)
            _delete_document_rows(conn, collection_id, registry_document_id)
            conn.execute("UPDATE collections SET updated_at = ?, generation = ? WHERE collection_id = ?", (now, uuid4().hex, collection_id))
            refresh_collection_topics(conn, store, collection_id)
            conn.commit()
    except (OSError, sqlite3.Error) as exc:
        return {"status": "error", "code": "COLLECTION_INDEX_REMOVE_FAILED", "message": str(exc), "document_id": registry_document_id}
    return {"status": "ok", "collection_id": collection_id, "document_id": registry_document_id, "removed": True}


# bm25() weights are positional in blocks_fts column-declaration order:
# collection_id, registry_document_id, block_id (UNINDEXED -> 0.0), then
# title=4, heading_path=2, preview=1.5, body=1, keywords=3 — mirroring the
# single-document _SEARCH_FIELD_WEIGHTS so title/keyword hits outrank body.
_BM25_RANK = "bm25(blocks_fts, 0.0, 0.0, 0.0, 4.0, 2.0, 1.5, 1.0, 3.0)"
_MAX_DOCUMENT_IDS = 100
_GROUP_TOP_REFS = 3
_FLAT_RERANK_SLACK = 16


def _row_region_score(row: sqlite3.Row) -> float:
    """BM25 score with the shared doc-region demotion applied."""
    region = doc_regions.infer_doc_region(
        json.loads(row["heading_path_json"]),
        row["title"],
        str(row["block_type"] or ""),
    )
    return round(float(-row["rank"]) * doc_regions.doc_region_multiplier(region), 6)


def _filter_sql(filters: SearchFilters) -> tuple[str, tuple[Any, ...]]:
    sql = []
    values: list[Any] = []
    for column, selected in (
        ("blocks.block_type", filters.block_types),
        ("filter_meta.doc_region", filters.doc_regions),
    ):
        if selected:
            sql.append(f"{column} IN ({', '.join('?' for _ in selected)})")
            values.extend(selected)
    if filters.min_confidence is not None:
        sql.append("filter_meta.confidence >= ?")
        values.append(filters.min_confidence)
    if filters.languages:
        sql.append(
            "EXISTS (SELECT 1 FROM json_each(filter_meta.languages_json) WHERE value IN (SELECT value FROM json_each(?)))"
        )
        values.append(_json(filters.languages))
    if filters.ocr is not None:
        sql.append("filter_meta.ocr = ?")
        values.append(filters.ocr)
    if filters.page is not None:
        # SQLite only binds signed 64-bit integers. IR physical page numbers
        # beyond that range cannot be evaluated by a collection index.
        largest_page = (1 << 63) - 1
        low, high = (
            filters.page.minimum or 1,
            min(filters.page.maximum or largest_page, largest_page),
        )
        if low > largest_page:
            sql.append("0")
        else:
            sql.append(
                "EXISTS (SELECT 1 FROM json_each(filter_meta.physical_pages_json) WHERE value BETWEEN ? AND ?)"
            )
            values.extend((low, high))
    return " AND " + " AND ".join(sql), tuple(values)


def _match_sql(
    document_id_count: int, filters_sql: str, *, rank_by_document: bool
) -> str:
    doc_filter = ""
    if document_id_count:
        placeholders = ", ".join("?" for _ in range(document_id_count))
        doc_filter = f" AND blocks.registry_document_id IN ({placeholders})"
    metadata_join = (
        "JOIN block_filter_metadata AS filter_meta ON filter_meta.source_rowid = blocks.rowid"
        if filters_sql
        else ""
    )
    matched = f"""
        SELECT blocks.*, documents.content_hash AS indexed_content_hash,
               documents.block_count AS doc_block_count,
               documents.page_count AS doc_page_count,
               {_BM25_RANK} AS rank
        FROM blocks_fts
        JOIN blocks ON blocks.rowid = blocks_fts.rowid
        JOIN documents ON documents.collection_id = blocks.collection_id
          AND documents.registry_document_id = blocks.registry_document_id
        {metadata_join}
        WHERE blocks_fts MATCH ? AND blocks.collection_id = ?{doc_filter}{filters_sql}
    """
    order_and_limit = "ORDER BY rank ASC, registry_document_id ASC, order_index ASC LIMIT ?"
    if not rank_by_document:
        return matched + order_and_limit

    # FTS5 bm25() must run at the MATCH level, below the two rollup windows.
    return f"""
        SELECT * FROM (
            SELECT matched.*,
                   ROW_NUMBER() OVER (
                       PARTITION BY matched.registry_document_id
                       ORDER BY matched.rank ASC, matched.order_index ASC
                   ) AS doc_rank,
                   COUNT(*) OVER (PARTITION BY matched.registry_document_id) AS doc_hit_count
            FROM ({matched}) AS matched
        )
        WHERE doc_rank <= ?
        {order_and_limit}
        """


def _provider_rows(
    conn: sqlite3.Connection,
    store: Path,
    collection_id: str,
    generation: str,
    query: str,
    scoped_ids: list[str],
    active: dict[str, dict[str, Any]],
    predicate: SearchFilters | None,
    provider: str,
) -> tuple[list[sqlite3.Row], dict[str, Any]]:
    scope = set(scoped_ids)
    request = retrievers.RetrievalRequest(
        query, collection_id, generation, tuple(sorted(scope))
    )
    candidates, reason = retrievers.request_candidates(provider, request)
    diagnostics = {
        "provider": provider,
        "mode": "lexical",
        "received": len(candidates),
        "accepted": 0,
    }
    if reason:
        return [], {**diagnostics, "reason": reason}
    accepted = []
    loaded = {}
    seen = set()
    duplicates = 0
    for candidate in candidates:
        if not isinstance(candidate, retrievers.RetrievalCandidate) or not all(
            isinstance(item, str) and item
            for item in (
                candidate.document_id,
                candidate.block_id,
                candidate.generation,
                candidate.source_id,
            )
        ):
            continue
        identity = (candidate.document_id, candidate.block_id)
        if identity in seen:
            duplicates += 1
            continue
        if candidate.generation != generation or (
            scope and candidate.document_id not in scope
        ):
            continue
        entry = active.get(candidate.document_id)
        if entry is None:
            continue
        row = conn.execute(
            """
            SELECT blocks.*, documents.content_hash AS indexed_content_hash,
                   documents.block_count AS doc_block_count, documents.page_count AS doc_page_count
            FROM blocks JOIN documents USING (collection_id, registry_document_id)
            WHERE blocks.collection_id = ? AND blocks.registry_document_id = ? AND blocks.block_id = ?
            """,
            (collection_id, *identity),
        ).fetchone()
        if (
            row is None
            or row["indexed_content_hash"] != entry.get("content_hash")
            or row["ir_document_id"] != candidate.source_id
        ):
            continue
        if candidate.document_id not in loaded:
            try:
                relative = Path(PurePosixPath(entry["ir_path"]))
                root = store.resolve()
                if relative.anchor or not (root / relative).resolve().is_relative_to(
                    root
                ):
                    continue
                doc, _ = _load_document(store, entry)
            except (OSError, TypeError, KeyError, ValueError):
                loaded[candidate.document_id] = None
            else:
                metadata = DocumentSearchMetadata(doc)
                loaded[candidate.document_id] = (
                    (doc, metadata) if doc.id == candidate.source_id else None
                )
        item = loaded[candidate.document_id]
        if item is None:
            continue
        doc, metadata = item
        block = metadata.blocks.get(candidate.block_id)
        if block is None or (
            predicate is not None and not predicate.matches(metadata.block(block))
        ):
            continue
        if document_block_text(doc, block) != row["body"]:
            continue
        seen.add(identity)
        accepted.append(row)
    diagnostics.update(
        accepted=len(accepted),
        duplicates=duplicates,
        discarded=len(candidates) - len(accepted) - duplicates,
    )
    if accepted:
        diagnostics["mode"] = "hybrid"
    else:
        diagnostics["reason"] = "no_verified_candidates"
    return accepted, diagnostics


def _fused_rows(
    lexical: list[sqlite3.Row], external: list[sqlite3.Row]
) -> list[tuple[float, sqlite3.Row]]:
    lexical = sorted(
        lexical,
        key=lambda row: (
            -_row_region_score(row),
            row["registry_document_id"],
            row["block_id"],
        ),
    )
    ranks: list[dict[tuple[str, str], int]] = []
    rows = {}
    for source in (lexical, external):
        ranked = {}
        for row in source:
            key = (row["registry_document_id"], row["block_id"])
            if key not in ranked:
                ranked[key] = len(ranked) + 1
                rows.setdefault(key, row)
                if len(ranked) == retrievers.CANDIDATE_LIMIT:
                    break
        ranks.append(ranked)
    scored = [
        (
            sum(1 / (retrievers.RRF_K + rank[key]) for rank in ranks if key in rank),
            ranks[0].get(key, 101),
            key,
        )
        for key in rows
    ]
    scored.sort(key=lambda item: (-item[0], item[1], item[2]))
    return [(round(score, 8), rows[key]) for score, _, key in scored]


def _hybrid_results(
    lexical: list[sqlite3.Row],
    external: list[sqlite3.Row],
    units: list[str],
    *,
    limit: int,
    offset: int,
    per_document_limit: int | None,
    group_by_document: bool,
) -> tuple[list[dict[str, Any]], bool]:
    counts: dict[str, int] = {}
    seen = set()
    flat = []
    grouped: dict[str, dict[str, Any]] = {}
    for score, row in _fused_rows(lexical, external):
        document_id = row["registry_document_id"]
        dedupe = row["dedupe_key"]
        if not group_by_document and dedupe and dedupe in seen:
            continue
        counts[document_id] = counts.get(document_id, 0) + 1
        if per_document_limit is not None and counts[document_id] > max(
            1, int(per_document_limit)
        ):
            continue
        result = _row_to_result(row, score=score, units=units)
        if not group_by_document:
            flat.append(result)
            if dedupe:
                seen.add(dedupe)
            continue
        group = grouped.setdefault(
            document_id,
            {
                "registry_document_id": document_id,
                "source_name": row["source_name"],
                "best_score": score,
                "top_snippet": result["snippet"],
                "hit_count": 0,
                "total_blocks": row["doc_block_count"],
                "page_count": row["doc_page_count"],
                "top_blocks": [],
            },
        )
        group["hit_count"] += 1
        if len(group["top_blocks"]) < _GROUP_TOP_REFS:
            for key in ("registry_document_id", "source_name", "citation_string"):
                result.pop(key, None)
            group["top_blocks"].append(result)
    ordered = list(grouped.values()) if group_by_document else flat
    return ordered[offset : offset + limit], len(ordered) > offset + limit


def _registry_generation(store: Path) -> str:
    try:
        status = (store / "registry.json").stat()
        return f"{status.st_ino}:{status.st_mtime_ns}:{status.st_ctime_ns}:{status.st_size}"
    except FileNotFoundError:
        return "empty"


def collection_snapshot(store: Path, collection_id: str) -> tuple[str, str] | None:
    """Read the collection and registry versions without initializing a database."""
    path = index_path(store)
    if not path.is_file():
        return None
    before = _registry_generation(store)
    with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        row = _collection_row(conn, collection_id)
    if row is None or row["index_version"] not in {"4", INDEX_VERSION}:
        return None
    if before != _registry_generation(store):
        raise SearchFilterError("The collection changed during the query.", code="STALE_CURSOR")
    generation = row["generation"] if "generation" in row.keys() else None
    if generation is None:
        # v4 lacks generations. Its published index timestamp and registry
        # revision are stable across WAL creation, cleanup and read checkpoints.
        generation = f'{row["index_version"]}:{row["created_at"]}:{row["updated_at"]}'
    return generation, before


@contextmanager
def collection_read_transaction(store: Path):
    """Use one SQLite snapshot for all queries in a compact batch."""
    with closing(_connect(store)) as conn:
        _init_schema(conn)
        if not conn.in_transaction:
            conn.execute("BEGIN")
        yield conn


def search_collection(
    store_dir: str | Path = registry_store.DEFAULT_STORE_DIR,
    query: str = "",
    collection_id: str = DEFAULT_COLLECTION_ID,
    limit: int = 20,
    offset: int = 0,
    per_document_limit: int | None = None,
    document_ids: list[str] | None = None,
    group_by_document: bool = False,
    filters: dict[str, Any] | None = None,
    cursor: str | None = None,
    retriever: str | None = None,
    *,
    include_paging_state: bool = False,
    allow_any_term: bool = True,
    query_groups: list[list[str]] | None = None,
    stable_order: bool = False,
    explain_groups: bool = True,
    keep_duplicate_sources: bool = False,
    _connection: sqlite3.Connection | None = None,
) -> ToolPayload:
    """Search the local collection index and return citation-ready block hits.

    With ``group_by_document`` the response pages over document-level rollups
    (exact hit_count, best_score, top snippet, up to three read-ready
    top_blocks per document) instead of a flat block list — the right shape
    for breadth questions like "which documents mention X".
    """

    try:
        predicate = parse_search_filters(filters)
        if cursor is not None and predicate is None:
            raise SearchFilterError(
                "A cursor requires the original metadata filters.",
                code="SEARCH_CURSOR_INVALID",
            )
    except SearchFilterError as exc:
        return {"status": "error", "code": exc.code, "message": str(exc)}
    if retriever is not None and (
        not isinstance(retriever, str) or not retriever.strip()
    ):
        return {
            "status": "error",
            "code": "RETRIEVER_INVALID",
            "message": "Provide a configured retriever name.",
        }
    store = Path(store_dir)
    limit = max(1, min(int(limit), 100))
    offset = max(0, int(offset))
    scoped_ids: list[str] = []
    if document_ids is not None:
        scoped_ids = [str(item).strip() for item in document_ids]
        if (
            not scoped_ids
            or any(not item for item in scoped_ids)
            or len(scoped_ids) > _MAX_DOCUMENT_IDS
        ):
            return {
                "status": "error",
                "code": "DOCUMENT_IDS_INVALID",
                "message": f"document_ids must contain 1-{_MAX_DOCUMENT_IDS} non-empty document ids.",
            }
    units = _query_units(query)
    and_query, or_query = _fts_query_variants(query)
    groups: list[dict[str, str]] = []
    if query_groups is not None:
        try:
            groups = _parse_query_groups(query_groups)
            if retriever is not None:
                raise ValueError("A candidate retriever cannot be combined with required query groups.")
        except ValueError as exc:
            return {"status": "error", "code": "QUERY_GROUPS_INVALID", "message": str(exc)}
        units.extend(variant for group in groups for variant in group.values())
        required = ["(" + " OR ".join(group) + ")" for group in groups]
        and_query = " AND ".join(filter(None, (and_query, *required)))
    if not and_query:
        return {
            "status": "ok",
            "collection_id": collection_id,
            "match_mode": None,
            "result_count": 0,
            "offset": offset,
            "has_more": False,
            "results": [],
        }
    if not index_path(store).exists():
        return {
            "status": "error",
            "code": "COLLECTION_INDEX_NOT_FOUND",
            "message": f"Collection index not found: {index_path(store)}",
        }

    # Per-document capping happens inside SQL via ROW_NUMBER, so fetching one
    # unit past the requested page (after the registry staleness post-filter)
    # keeps has_more exact without over-fetch multipliers. In grouped mode the
    # paging unit is a document, and each contributes at most doc_rank_cap rows.
    if group_by_document:
        doc_rank_cap = _GROUP_TOP_REFS
        if per_document_limit is not None:
            doc_rank_cap = max(1, min(int(per_document_limit), _GROUP_TOP_REFS))
    else:
        doc_rank_cap = (
            max(1, int(per_document_limit)) if per_document_limit is not None else None
        )
    filters_sql, filter_params = (
        _filter_sql(predicate) if predicate is not None else ("", ())
    )
    match_sql = _match_sql(
        len(scoped_ids), filters_sql, rank_by_document=doc_rank_cap is not None
    )
    fingerprint = None
    external = []
    diagnostics = None
    try:
        registry_generation = (
            _registry_generation(store)
            if predicate is not None or retriever is not None
            else None
        )
        active_entries = _active_registry_entry_map(store)
        with (nullcontext(_connection) if _connection is not None else _connect(store)) as conn:
            if _connection is None:
                _init_schema(conn)
            indexed = None
            if predicate is not None or retriever is not None or groups or stable_order:
                if not conn.in_transaction:
                    conn.execute("BEGIN")
            if predicate is not None or retriever is not None:
                indexed = _collection_row(conn, collection_id)
            if predicate is not None:
                if indexed is None:
                    return {
                        "status": "error",
                        "code": "COLLECTION_INDEX_NOT_FOUND",
                        "message": f"Collection index not found: {collection_id}",
                    }
                if (
                    indexed["index_version"] != INDEX_VERSION
                    or not indexed["generation"]
                ):
                    return {
                        "status": "error",
                        "code": "COLLECTION_INDEX_VERSION_OUTDATED",
                        "message": "Run documa index-collection to rebuild the metadata index.",
                        "collection_id": collection_id,
                        "index_version": indexed["index_version"],
                    }
            if retriever is not None:
                if (
                    indexed is not None
                    and indexed["generation"]
                    and indexed["index_version"] == INDEX_VERSION
                ):
                    external, diagnostics = _provider_rows(
                        conn,
                        store,
                        collection_id,
                        indexed["generation"],
                        query,
                        scoped_ids,
                        active_entries,
                        predicate,
                        retriever,
                    )
                else:
                    diagnostics = {
                        "provider": retriever,
                        "mode": "lexical",
                        "reason": "retriever_index_unavailable",
                    }
            if predicate is not None:
                fingerprint = paging_fingerprint(
                    f"{indexed['generation']}:{registry_generation}",
                    predicate,
                    {
                        "query": query,
                        "collection_id": collection_id,
                        "document_ids": sorted(set(scoped_ids)),
                        "group_by_document": group_by_document,
                        "per_document_limit": per_document_limit,
                        **({"allow_any_term": False} if not allow_any_term else {}),
                        **({"query_groups": query_groups} if groups else {}),
                        **(
                            {
                                "retriever": retriever,
                                "candidates": [
                                    (row["registry_document_id"], row["block_id"])
                                    for row in external
                                ],
                            }
                            if retriever is not None
                            else {}
                        ),
                    },
                )
                if cursor is not None:
                    offset = decode_search_cursor(cursor, fingerprint)
            fetch_budget = offset + limit + 1
            if external:
                fetch_limit = retrievers.CANDIDATE_LIMIT + _FLAT_RERANK_SLACK
            elif predicate is not None or stable_order:
                # Filtered ranking and duplicate suppression use one stable set
                # across pages, then apply output limits in the same order.
                fetch_limit = -1
            elif group_by_document and doc_rank_cap is not None:
                fetch_limit = fetch_budget * doc_rank_cap
            else:
                fetch_limit = fetch_budget + _FLAT_RERANK_SLACK
            # All query units are required first; fall back to any-unit matching
            # only when the strict query finds nothing, and say so in match_mode
            # so callers know precision was degraded.
            match_mode = "all_groups" if groups else "all_terms"
            base_params = (
                collection_id,
                *scoped_ids,
                *filter_params,
                *((doc_rank_cap,) if doc_rank_cap is not None else ()),
                fetch_limit,
            )
            rows = conn.execute(match_sql, (and_query, *base_params)).fetchall()
            if not groups and allow_any_term and not rows and or_query != and_query:
                match_mode = "any_term"
                rows = conn.execute(match_sql, (or_query, *base_params)).fetchall()
            if (
                predicate is not None or retriever is not None
            ) and registry_generation != _registry_generation(store):
                raise SearchFilterError(
                    "The collection registry changed during the search. Restart without a cursor.",
                    code="SEARCH_CURSOR_INVALID",
                )
            payload = _collection_results(
                rows, active_entries, units, collection_id=collection_id, limit=limit,
                offset=offset, fetch_budget=fetch_budget, per_document_limit=per_document_limit,
                group_by_document=group_by_document, fingerprint=fingerprint,
                include_paging_state=include_paging_state, match_mode=match_mode,
                external=external, diagnostics=diagnostics,
                keep_duplicate_sources=keep_duplicate_sources,
            )
            if groups and explain_groups:
                _explain_query_groups(
                    conn, groups, rows, payload["results"], grouped=group_by_document
                )
            return payload
    except SearchFilterError as exc:
        return {"status": "error", "code": exc.code, "message": str(exc)}
    except sqlite3.OperationalError as exc:
        return {
            "status": "error",
            "code": "FTS_QUERY_INVALID",
            "message": str(exc),
            "query": query,
        }
    except (OSError, ValueError) as exc:
        return {"status": "error", "code": "REGISTRY_LOAD_FAILED", "message": str(exc)}
    except sqlite3.Error as exc:
        return {
            "status": "error",
            "code": "COLLECTION_SEARCH_FAILED",
            "message": str(exc),
        }

def _collection_results(
    rows: list[sqlite3.Row],
    active_entries: dict[str, dict[str, Any]],
    units: list[str],
    *,
    collection_id: str,
    limit: int,
    offset: int,
    fetch_budget: int,
    per_document_limit: int | None,
    group_by_document: bool,
    fingerprint: str | None,
    include_paging_state: bool,
    match_mode: str,
    external: list[sqlite3.Row],
    diagnostics: dict[str, Any] | None,
    keep_duplicate_sources: bool = False,
) -> ToolPayload:
    if external:
        lexical = [
            row
            for row in rows
            if (entry := active_entries.get(row["registry_document_id"]))
            and entry.get("content_hash") == row["indexed_content_hash"]
        ]
        results, more = _hybrid_results(
            lexical,
            external,
            units,
            limit=limit,
            offset=offset,
            per_document_limit=per_document_limit,
            group_by_document=group_by_document,
        )
        return {
            "status": "ok",
            "collection_id": collection_id,
            "match_mode": match_mode,
            "result_count": len(results),
            "offset": offset,
            "has_more": more,
            "results": results,
            "retrieval": diagnostics,
            **(
                {"group_by_document": True, "document_count": len(results)}
                if group_by_document
                else {}
            ),
            **(
                {"paging_fingerprint": fingerprint}
                if fingerprint and include_paging_state
                else {}
            ),
            **(
                {
                    "next_cursor": encode_search_cursor(
                        fingerprint, offset + len(results)
                    )
                }
                if fingerprint and more
                else {}
            ),
        }
    retrieval_notice = {"retrieval": diagnostics} if diagnostics is not None else {}
    if group_by_document:
        rollups: list[dict[str, Any]] = []
        by_doc: dict[str, dict[str, Any]] = {}
        for row in rows:
            doc_id = row["registry_document_id"]
            active_entry = active_entries.get(doc_id)
            if (
                active_entry is None
                or active_entry.get("content_hash") != row["indexed_content_hash"]
            ):
                continue
            rollup = by_doc.get(doc_id)
            block_result = _row_to_result(
                row, score=_row_region_score(row), units=units
            )
            if rollup is None:
                if len(rollups) >= fetch_budget:
                    continue
                rollup = {
                    "registry_document_id": doc_id,
                    "source_name": row["source_name"],
                    # Exact: the window COUNT runs before the doc_rank cut.
                    "hit_count": int(row["doc_hit_count"]),
                    "best_score": block_result["score"],
                    "top_snippet": block_result["snippet"],
                    "total_blocks": row["doc_block_count"],
                    "page_count": row["doc_page_count"],
                    "top_blocks": [],
                }
                by_doc[doc_id] = rollup
                rollups.append(rollup)
            # The rollup already identifies the document; nested top blocks
            # only need block-level routing fields.
            for repeated_key in (
                "registry_document_id",
                "source_name",
                "citation_string",
            ):
                block_result.pop(repeated_key, None)
            rollup["top_blocks"].append(block_result)
        results = rollups[offset : offset + limit]
        return {
            "status": "ok",
            "collection_id": collection_id,
            "match_mode": match_mode,
            "group_by_document": True,
            "result_count": len(results),
            "document_count": len(results),
            "offset": offset,
            "has_more": len(rollups) > offset + limit,
            **(
                {"paging_fingerprint": fingerprint}
                if fingerprint and include_paging_state
                else {}
            ),
            **(
                {
                    "next_cursor": encode_search_cursor(
                        fingerprint, offset + len(results)
                    )
                }
                if fingerprint and len(rollups) > offset + limit
                else {}
            ),
            "results": results,
            **retrieval_notice,
        }

    # Flat hits share the single-document ranking discipline: exact duplicates
    # (same content hash) are suppressed and navigation/boilerplate regions are
    # demoted before the page is cut.
    scored: list[tuple[float, sqlite3.Row]] = []
    seen_hashes: set[tuple[str, str]] = set()
    for row in rows:
        doc_id = row["registry_document_id"]
        active_entry = active_entries.get(doc_id)
        if (
            active_entry is None
            or active_entry.get("content_hash") != row["indexed_content_hash"]
        ):
            continue
        dedupe_key = str(row["dedupe_key"] or "")
        scoped_key = (doc_id if keep_duplicate_sources else "", dedupe_key)
        if dedupe_key and scoped_key in seen_hashes:
            continue
        if dedupe_key:
            seen_hashes.add(scoped_key)
        scored.append((_row_region_score(row), row))
    scored.sort(
        key=lambda item: (
            -item[0],
            item[1]["registry_document_id"],
            item[1]["block_id"],
        )
    )

    results = [
        _row_to_result(row, score=score, units=units)
        for score, row in scored[offset : offset + limit]
    ]
    return {
        "status": "ok",
        "collection_id": collection_id,
        "match_mode": match_mode,
        "result_count": len(results),
        "offset": offset,
        "has_more": len(scored) > offset + limit,
        **(
            {"paging_fingerprint": fingerprint}
            if fingerprint and include_paging_state
            else {}
        ),
        **(
            {"next_cursor": encode_search_cursor(fingerprint, offset + len(results))}
            if fingerprint and len(scored) > offset + limit
            else {}
        ),
        "results": results,
        **retrieval_notice,
    }


def store_collection_health(
    store_dir: str | Path = registry_store.DEFAULT_STORE_DIR,
    collection_id: str = DEFAULT_COLLECTION_ID,
) -> ToolPayload:
    path = index_path(store_dir)
    if not path.exists():
        return {
            "status": "warning",
            "code": "COLLECTION_INDEX_NOT_FOUND",
            "collection_id": collection_id,
            "index_path": str(path),
        }
    try:
        with _connect(store_dir) as conn:
            _init_schema(conn)
            collection = conn.execute(
                "SELECT * FROM collections WHERE collection_id = ?", (collection_id,)
            ).fetchone()
            if collection is None:
                return {
                    "status": "warning",
                    "code": "COLLECTION_INDEX_NOT_FOUND",
                    "collection_id": collection_id,
                    "index_path": str(path),
                }
            indexed_documents = conn.execute(
                "SELECT registry_document_id, content_hash FROM documents WHERE collection_id = ?", (collection_id,)
            ).fetchall()
            document_count = len(indexed_documents)
            block_count = conn.execute(
                "SELECT COUNT(*) FROM blocks WHERE collection_id = ?", (collection_id,)
            ).fetchone()[0]
        active_entries = _active_registry_entry_map(Path(store_dir))
    except sqlite3.Error as exc:
        return {"status": "error", "code": "COLLECTION_INDEX_CORRUPTED", "message": str(exc), "index_path": str(path)}
    except (OSError, ValueError) as exc:
        return {"status": "error", "code": "REGISTRY_LOAD_FAILED", "message": str(exc), "index_path": str(path)}

    indexed_hashes = {row["registry_document_id"]: row["content_hash"] for row in indexed_documents}
    active_hashes = {doc_id: entry.get("content_hash") for doc_id, entry in active_entries.items()}
    missing_from_index = sorted(set(active_hashes) - set(indexed_hashes))
    stale_documents = sorted(
        doc_id for doc_id, content_hash in indexed_hashes.items() if active_hashes.get(doc_id) != content_hash
    )
    index_version_outdated = str(collection["index_version"]) != INDEX_VERSION
    stale = bool(missing_from_index or stale_documents or index_version_outdated)

    return {
        "status": "warning" if stale else "ok",
        "code": "COLLECTION_INDEX_STALE" if stale else None,
        "collection_id": collection_id,
        "index_path": str(path),
        "index_version": collection["index_version"],
        "index_version_outdated": index_version_outdated,
        "updated_at": collection["updated_at"],
        "document_count": document_count,
        "active_document_count": len(active_entries),
        "block_count": block_count,
        "missing_from_index": missing_from_index,
        "stale_documents": stale_documents,
    }
