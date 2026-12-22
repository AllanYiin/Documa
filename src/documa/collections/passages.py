"""Read-only passage location in a packed Collection transaction."""

from __future__ import annotations

import json
import re
import sqlite3
from time import perf_counter
import unicodedata

from documa.collections.collection_store import CollectionStore, CollectionStoreError, _active_document


def _compact(value: str) -> str:
    # Transform comparison keys only. The actual evidence always comes from IR.
    value = unicodedata.normalize("NFKC", value).casefold().replace("\u00ad", "")
    value = re.sub(r"(?<=\w)[‐‑-][ \t]*[\r\n]+\s*(?=\w)", "", value)
    return "".join(value.split())


def scan_collection_literals(store: CollectionStore, literals: list[str], *, document_id: str | None = None) -> dict:
    """Check many spelling variants in one pass before declaring an evidence gap.

    This broader scan includes headings and references. A boundary match or
    punctuation-insensitive match is only a lead, never a verified quotation.
    """
    if (
        not isinstance(literals, list) or not 1 <= len(literals) <= 64
        or any(not isinstance(t, str) or len(t) > 512 for t in literals)
        or (document_id is not None and (not isinstance(document_id, str) or not document_id.strip()))
    ):
        return {"status": "error", "code": "INVALID_QUERY"}

    def key(text):
        return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text).casefold())

    terms = {term: key(term) for term in literals}
    if not all(terms.values()):
        return {"status": "error", "code": "INVALID_QUERY"}
    started = perf_counter()
    items = {term: {"matching_blocks": 0, "boundary_hits": 0, "locations": []} for term in terms}
    documents = set()
    blocks = 0
    try:
        with store.connection() as conn:
            conn.execute("BEGIN")
            collection, generation, _ = store.continuation_context(conn)
            if document_id is not None:
                document_id = document_id.strip()
                _active_document(conn, document_id)
            rows = conn.execute("""
                SELECT b.registry_document_id, b.source_name, b.block_id, b.body, b.title,
                       b.page_refs_json, b.block_type, m.doc_region
                FROM blocks b JOIN packed_documents d ON d.document_id=b.registry_document_id
                LEFT JOIN block_filter_metadata m ON m.source_rowid=b.rowid
                WHERE b.collection_id=? AND d.status='active'
                  AND (? IS NULL OR b.registry_document_id=?)
                ORDER BY b.registry_document_id, b.order_index, b.rowid
            """, (collection, document_id, document_id))
            previous_doc = previous_id = None
            tail = ""
            width = max(map(len, terms.values())) - 1
            for row in rows:
                doc = row["registry_document_id"]
                documents.add(doc)
                blocks += 1
                if doc != previous_doc:
                    tail = ""
                text = key(row["body"] or row["title"] or "")
                if not text:
                    continue
                joined = tail + text[:width]
                for term, needle in terms.items():
                    direct = needle in text
                    boundary = bool(tail) and 0 <= joined.find(needle, max(0, len(tail) - len(needle) + 1)) < len(tail)
                    if not direct and not boundary:
                        continue
                    item = items[term]
                    item["matching_blocks"] += int(direct)
                    item["boundary_hits"] += int(boundary)
                    if len(item["locations"]) < 10:
                        item["locations"].append({
                            "document_id": doc, "source": row["source_name"], "block_id": row["block_id"],
                            "page_refs": json.loads(row["page_refs_json"]), "doc_region": row["doc_region"],
                            "block_type": row["block_type"], "within_block": direct,
                            **({"previous_block_id": previous_id} if boundary else {}),
                        })
                previous_doc, previous_id = doc, row["block_id"]
                tail = text[-width:] if width else ""
    except CollectionStoreError as exc:
        return {"status": "error", "code": exc.code, "message": str(exc)}
    except (OSError, sqlite3.Error, ValueError) as exc:
        return {"status": "error", "code": "COLLECTION_SCAN_FAILED", "message": str(exc)}
    return {
        "status": "ok", "generation": generation, "documents_scanned": len(documents),
        "blocks_scanned": blocks, "items": items, "scan_ms": round((perf_counter() - started) * 1000, 3),
    }


def locate_passages(store, conn, query, document_id, page, offset, normalized):
    """Fetch three hits and a continuation signal, scoped to the same generation."""
    collection, generation, _ = store.continuation_context(conn)
    if document_id is not None:
        _active_document(conn, document_id)
    if not normalized:
        filters = {"block_type": ["paragraph", "table"], "doc_region": ["body", "appendix"]}
        if page is not None:
            filters["page"] = {"min": page, "max": page}
        result = store.search_at(
            conn, query=query, document_ids=[document_id] if document_id else None,
            filters=filters, allow_any_term=False, limit=3, offset=offset, stable_order=True,
            keep_duplicate_sources=True,
        )
        if result["status"] != "ok":
            raise CollectionStoreError(result["code"], result.get("message", "Search failed"))
        if not result.get("match_mode"):
            raise CollectionStoreError("INVALID_QUERY", "Provide searchable terms.")
        return generation, result["results"], result["has_more"]

    # Explicit last-resort scan, never a silent relaxation of an AND query.
    needle = _compact(query)
    if not needle:
        raise CollectionStoreError("INVALID_QUERY", "Provide a non-empty literal.")
    rows = conn.execute("""
        SELECT b.registry_document_id, b.source_name, b.block_id, b.body, m.physical_pages_json
        FROM blocks b JOIN block_filter_metadata m ON m.source_rowid=b.rowid
        JOIN packed_documents d ON d.document_id=b.registry_document_id
        WHERE b.collection_id=? AND d.status='active'
          AND (? IS NULL OR b.registry_document_id=?)
          AND b.block_type IN ('paragraph','table') AND m.doc_region IN ('body','appendix')
        ORDER BY b.rowid
    """, (collection, document_id, document_id))
    hits = []
    for row in rows:
        if page is not None and page not in json.loads(row["physical_pages_json"]):
            continue
        if needle not in _compact(row["body"] or ""):
            continue
        if offset:
            offset -= 1
        elif len(hits) == 3:
            return generation, hits, True
        else:
            hits.append(row)
    return generation, hits, False
