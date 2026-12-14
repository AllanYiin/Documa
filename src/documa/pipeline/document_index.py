"""Build and read a disposable search projection of persisted DocumentIR blocks."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import asdict, dataclass, replace
from functools import lru_cache
from pathlib import Path

from documa.core.fingerprints import stable_simhash
from documa.core.ir import DocumentBlockIR, DocumentIR, to_plain_data
from documa.core.search_filters import BlockMetadata
from documa.core.serialization import document_from_plain_data
from documa.pipeline.block_tree import document_block_text
from documa.pipeline.page_refs import ensure_page_citation_map
from documa.pipeline.search_metadata import DocumentSearchMetadata

_PROJECTION_VERSION = "2"
_SEARCH_METADATA = ("search_terms", "keyword_terms", "new_word_terms", "source_block_type", "role", "office_math_refs", "office_cell_refs")


@dataclass(slots=True)
class IndexedDocument:
    document: DocumentIR
    source_digest: str
    filters: dict[str, BlockMetadata]
    body_lengths: dict[str, int]
    candidate_bodies: dict[str, str]
    candidate_fingerprints: dict[str, int]


def searchable_fields(block: DocumentBlockIR) -> dict[str, str]:
    return {
        "title": block.title or "",
        "preview": block.text_preview or "",
        "type": block.type.value,
        "search_terms": " ".join(str(item) for item in block.metadata.get("search_terms", [])),
        "keywords": " ".join(str(item) for item in block.metadata.get("keyword_terms", [])),
        "new_words": " ".join(str(item.get("term")) for item in block.metadata.get("new_word_terms", [])),
    }


def document_file_version(path: Path) -> str:
    stat = path.stat()
    return f"{stat.st_dev}:{stat.st_ino}:{stat.st_size}:{stat.st_mtime_ns}:{stat.st_ctime_ns}"


def write_document_projection(
    conn: sqlite3.Connection,
    document: DocumentIR,
    source_version: str,
    source_texts: dict[str, str],
) -> None:
    try:
        conn.execute(
            "CREATE VIRTUAL TABLE document_trigrams "
            "USING fts5(text, tokenize='trigram case_sensitive 1', content='')"
        )
    except sqlite3.OperationalError as exc:
        if "no such module" in str(exc) or "no such tokenizer" in str(exc):
            return
        raise
    conn.execute(
        "CREATE TABLE document_search_blocks (rowid INTEGER PRIMARY KEY, block_id TEXT NOT NULL UNIQUE, "
        "body TEXT NOT NULL, chars INTEGER NOT NULL, filter_metadata TEXT NOT NULL, fingerprint TEXT NOT NULL)"
    )
    search_metadata = DocumentSearchMetadata(document)
    page_citations = ensure_page_citation_map(document)
    projection = DocumentIR(
        id=document.id,
        source_name=document.source_name,
        parser=document.parser,
        ir_version=document.ir_version,
        document_blocks=[
            replace(
                block, source_chunk_ids=[], bbox_refs=[],
                metadata={key: block.metadata[key] for key in _SEARCH_METADATA if key in block.metadata},
            )
            for block in document.document_blocks
        ],
        metadata={"page_citations": page_citations, "page_ref_kind": document.metadata["page_ref_kind"]},
    )
    for rowid, block in enumerate(document.document_blocks, 1):
        body = document_block_text(document, block, text_by_id=source_texts)
        combined = " ".join((*searchable_fields(block).values(), body)).casefold().replace("\0", "\ufffd")
        ranking_text = " ".join(part for part in (block.title, block.text_preview, body) if part)
        conn.execute(
            "INSERT INTO document_search_blocks VALUES (?, ?, ?, ?, ?, ?)",
            (
                rowid, block.id, body, len(body),
                json.dumps(asdict(search_metadata.block(block)), ensure_ascii=False),
                f"{stable_simhash(ranking_text):016x}",
            ),
        )
        conn.execute("INSERT INTO document_trigrams(rowid, text) VALUES(?, ?)", (rowid, combined))
    conn.executemany(
        "INSERT INTO metadata(key, value) VALUES (?, ?)",
        (
            ("document_projection_version", _PROJECTION_VERSION),
            ("document_source_version", source_version),
            ("document_projection", json.dumps(to_plain_data(projection), ensure_ascii=False, separators=(",", ":"))),
        ),
    )


def _candidate_match(terms: tuple[str, ...]) -> str | None:
    trigrams = []
    for term in terms:
        # A quoted phrase can cross fields in legacy search. A run of at
        # least three characters without whitespace must lie in one field.
        piece = next((part[:3] for part in term.casefold().split() if len(part) >= 3), "")
        if not piece or "\0" in term:
            return None
        trigrams.append('"' + piece.replace('"', '""') + '"')
    return " OR ".join(dict.fromkeys(trigrams)) or None


@lru_cache(maxsize=4)
def _structure(
    index_path: Path, index_version: str, source_version: str,
) -> tuple[DocumentIR, str, dict[str, BlockMetadata], dict[str, int]] | None:
    with closing(sqlite3.connect(f"{index_path.as_uri()}?mode=ro", uri=True)) as conn:
        conn.execute("BEGIN")
        metadata = dict(conn.execute(
            "SELECT key, value FROM metadata WHERE key IN "
            "('document_projection_version', 'document_source_version', 'source_digest', 'document_projection')"
        ))
        if (
            metadata.get("document_projection_version") != _PROJECTION_VERSION
            or metadata.get("document_source_version") != source_version
        ):
            return None
        document = document_from_plain_data(json.loads(metadata["document_projection"]))
        rows = conn.execute("SELECT block_id, chars, filter_metadata FROM document_search_blocks").fetchall()
    lengths = {row[0]: row[1] for row in rows}
    if (
        document_file_version(index_path) != index_version
        or not document.document_blocks
        or set(lengths) != {block.id for block in document.document_blocks}
    ):
        return None
    filters = {row[0]: BlockMetadata(**json.loads(row[2])) for row in rows}
    return document, metadata["source_digest"], filters, lengths


def load_document_projection(ir_path: Path, index_path: Path, terms: tuple[str, ...]) -> IndexedDocument | None:
    match = _candidate_match(terms)
    if not match or not index_path.is_file():
        return None
    try:
        source_version = document_file_version(ir_path)
        index_path = index_path.resolve()
        index_version = document_file_version(index_path)
        structure = _structure(index_path, index_version, source_version)
        if structure is None:
            return None
        with closing(sqlite3.connect(f"{index_path.as_uri()}?mode=ro", uri=True)) as conn:
            rows = conn.execute(
                "SELECT search.block_id, search.body, search.fingerprint FROM document_trigrams "
                "JOIN document_search_blocks AS search ON search.rowid = document_trigrams.rowid "
                "WHERE document_trigrams MATCH ?",
                (match,),
            ).fetchall()
        if (
            document_file_version(ir_path) != source_version
            or document_file_version(index_path) != index_version
        ):
            return None
        return IndexedDocument(
            *structure,
            candidate_bodies={row[0]: row[1] for row in rows},
            candidate_fingerprints={row[0]: int(row[2], 16) for row in rows},
        )
    except (OSError, sqlite3.Error, KeyError, TypeError, ValueError):
        return None
