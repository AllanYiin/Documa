"""Opt-in collection topic navigation backed by indexed source witnesses."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re
import sqlite3
from typing import Any
from urllib.parse import unquote, urlsplit

from documa.collections.sqlite_index import (
    _active_registry_entry_map,
    _filter_sql,
    _load_document,
    _query_units,
    search_collection,
)
from documa.core.search_filters import parse_search_filters

_RECIPE = 2
_MAX_TERMS = 8
_MAX_NEIGHBORS = 32
_WORD = re.compile(r"[^\W_][\w-]{1,63}", re.UNICODE)
_LINK = re.compile(r"\[[^\]\n]{1,256}\]\(([^)\s]{1,512})\)")
_COMMON = frozenset("about after and before document for from into introduction overview report results section the this with".split())


def _terms(text: str) -> list[str]:
    return [match.casefold() for match in _WORD.findall(text) if match.casefold() not in _COMMON]


def _has_schema(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='collection_topic_state'").fetchone() is not None


def _ensure_schema(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS collection_topic_state (
        collection_id TEXT PRIMARY KEY REFERENCES collections(collection_id) ON DELETE CASCADE,
        generation TEXT NOT NULL, recipe INTEGER NOT NULL
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS collection_topic_terms (
        block_rowid INTEGER NOT NULL REFERENCES blocks(rowid) ON DELETE CASCADE,
        term TEXT NOT NULL, relation TEXT NOT NULL, text_hash TEXT NOT NULL,
        PRIMARY KEY(block_rowid, term)
    ) WITHOUT ROWID""")
    conn.execute("CREATE INDEX IF NOT EXISTS collection_topic_lookup ON collection_topic_terms(term)")
    conn.execute("""CREATE TABLE IF NOT EXISTS collection_topic_refs (
        block_rowid INTEGER NOT NULL REFERENCES blocks(rowid) ON DELETE CASCADE,
        target_document_id TEXT NOT NULL, PRIMARY KEY(block_rowid, target_document_id)
    ) WITHOUT ROWID""")
    conn.execute("""CREATE TABLE IF NOT EXISTS collection_topic_sources (
        collection_id TEXT NOT NULL REFERENCES collections(collection_id) ON DELETE CASCADE,
        document_id TEXT NOT NULL, authors_json TEXT NOT NULL, published_on TEXT,
        PRIMARY KEY(collection_id, document_id)
    ) WITHOUT ROWID""")


def _state(conn: sqlite3.Connection, collection_id: str):
    if not _has_schema(conn):
        return None
    return conn.execute(
        "SELECT generation,recipe FROM collection_topic_state WHERE collection_id=?", (collection_id,),
    ).fetchone()


def _links(text: str, sources: dict[str, list[str]], document: str) -> set[str]:
    targets = set()
    for raw in _LINK.findall(text):
        try:
            url = urlsplit(raw)
        except ValueError:
            continue
        if not url.scheme and not url.netloc and url.path:
            local = PurePosixPath(unquote(url.path).replace("\\", "/"))
            if len(local.parts) != 1 or local.is_absolute():
                continue
            name = local.name.casefold()
            possible = sources.get(name, [])
            if len(possible) == 1 and possible[0] != document:
                targets.add(possible[0])
    return targets


def refresh_collection_topics(
    conn: sqlite3.Connection, store: Path, collection_id: str, *, enabled: bool | None = None,
    source_metadata=None,
) -> dict[str, Any] | None:
    """Refresh separately identifiable derived tables in the caller's transaction."""
    previous = _state(conn, collection_id)
    if enabled is None and previous is None:
        return None
    if enabled is False and previous is None:
        return {"state": "disabled"}
    _ensure_schema(conn)
    for statement in (
        "DELETE FROM collection_topic_terms WHERE block_rowid IN (SELECT rowid FROM blocks WHERE collection_id=?)",
        "DELETE FROM collection_topic_refs WHERE block_rowid IN (SELECT rowid FROM blocks WHERE collection_id=?)",
        "DELETE FROM collection_topic_sources WHERE collection_id=?",
        "DELETE FROM collection_topic_state WHERE collection_id=?",
    ):
        conn.execute(statement, (collection_id,))
    if enabled is False:
        return {"state": "disabled"}
    row = conn.execute("SELECT generation FROM collections WHERE collection_id=?", (collection_id,)).fetchone()
    if row is None or not row["generation"]:
        raise ValueError("A collection generation is required for topic navigation.")
    names = defaultdict(list)
    for document in conn.execute(
        "SELECT registry_document_id,source_name,ir_path FROM documents WHERE collection_id=? AND status='active'",
        (collection_id,),
    ):
        identifier = document["registry_document_id"]
        names[identifier.casefold()].append(identifier)
        if document["source_name"]:
            name = PurePosixPath(document["source_name"].replace("\\", "/")).name.casefold()
            if name != identifier.casefold():
                names[name].append(identifier)
        metadata = (
            source_metadata(identifier) if source_metadata is not None
            else _load_document(store, document)[0].metadata
        )
        authors = metadata.get("authors") or metadata.get("author")
        if isinstance(authors, str):
            authors = [authors]
        normalized = sorted({name.strip().casefold() for name in authors if isinstance(name, str) and name.strip()}) if isinstance(authors, list) else []
        published = metadata.get("published_at") or metadata.get("publication_date")
        try:
            published = date.fromisoformat(published[:10]).isoformat() if isinstance(published, str) else None
        except ValueError:
            published = None
        if normalized or published:
            conn.execute(
                "INSERT INTO collection_topic_sources VALUES(?,?,?,?)",
                (collection_id, identifier, json.dumps(normalized, ensure_ascii=False), published),
            )
    term_count = 0
    reference_count = 0
    for block in conn.execute(
        """SELECT rowid,registry_document_id,title,heading_path_json,keywords_json,body
             FROM blocks WHERE collection_id=? ORDER BY rowid""", (collection_id,),
    ):
        headings = [block["title"] or "", *json.loads(block["heading_path_json"])]
        keywords = json.loads(block["keywords_json"])
        selected = {}
        for heading in headings:
            for term in _terms(heading):
                selected.setdefault(term, "heading_contains")
        for keyword in keywords:
            for term in _terms(keyword):
                selected.setdefault(term, "keyword")
        # Body-only witnesses remain useful when a document has no heading or keyword metadata.
        text = block["body"] or ""
        if not selected:
            for term in _terms(text[:400]):
                selected.setdefault(term, "body")
        digest = sha256(text.encode("utf-8")).hexdigest()
        values = list(selected.items())[:_MAX_TERMS]
        conn.executemany(
            "INSERT INTO collection_topic_terms VALUES(?,?,?,?)",
            [(block["rowid"], term, relation, digest) for term, relation in values],
        )
        term_count += len(values)
        targets = sorted(_links(text, names, block["registry_document_id"]))[:_MAX_TERMS]
        conn.executemany("INSERT INTO collection_topic_refs VALUES(?,?)", [(block["rowid"], target) for target in targets])
        reference_count += len(targets)
    conn.execute("INSERT INTO collection_topic_state VALUES(?,?,?)", (collection_id, row["generation"], _RECIPE))
    return {"state": "ready", "generation": row["generation"], "term_occurrences": term_count, "references": reference_count}


def _related_terms(conn, collection_id, terms, active, filters):
    if not terms:
        return []
    predicate = parse_search_filters(filters)
    filter_sql, filter_args = _filter_sql(predicate) if predicate is not None else ("", ())
    # A repeated block contributes only one witness, even across different files.
    # Filters and document scope are applied to witnesses before ranking.
    return conn.execute(
        f"""WITH witnesses AS (
            SELECT related.term, related.text_hash,
                   MIN(blocks.registry_document_id) AS document,
                   MAX(CASE WHEN related.relation='heading_contains' THEN 1 ELSE 0 END) AS heading
              FROM collection_topic_terms anchor
              JOIN collection_topic_terms related ON related.block_rowid=anchor.block_rowid
              JOIN blocks ON blocks.rowid=anchor.block_rowid
              JOIN json_each(?) visible ON visible.key=blocks.registry_document_id
              JOIN documents AS current_document ON current_document.collection_id=blocks.collection_id
                    AND current_document.registry_document_id=blocks.registry_document_id
                    AND current_document.content_hash=visible.value
              LEFT JOIN block_filter_metadata filter_meta ON filter_meta.source_rowid=blocks.rowid
             WHERE blocks.collection_id=? AND anchor.term IN (SELECT value FROM json_each(?))
               AND related.term NOT IN (SELECT value FROM json_each(?)) {filter_sql}
             GROUP BY related.term,related.text_hash
        ) SELECT term,COUNT(*) AS witnesses,COUNT(DISTINCT document) AS documents,MAX(heading) AS heading
          FROM witnesses GROUP BY term HAVING witnesses>=2
         ORDER BY documents DESC,witnesses DESC,heading DESC,term LIMIT ?""",
        (json.dumps(active), collection_id, json.dumps(terms), json.dumps(terms), *filter_args, _MAX_NEIGHBORS),
    ).fetchall()


def search_collection_topics(
    conn: sqlite3.Connection, store: Path, collection_id: str, query: str, *,
    limit: int, offset: int, filters, document_ids, query_groups, packed=None,
) -> dict[str, Any]:
    def lexical(text, *, search_limit, search_offset=0, only=None, groups=None):
        options = dict(
            query=text, collection_id=collection_id, limit=search_limit, offset=search_offset, filters=filters,
            document_ids=document_ids if only is None else only, query_groups=groups,
            allow_any_term=False, stable_order=True, explain_groups=False, keep_duplicate_sources=True,
        )
        return packed.search_at(conn, **options) if packed is not None else search_collection(store, _connection=conn, **options)

    state = _state(conn, collection_id)
    collection = conn.execute("SELECT generation FROM collections WHERE collection_id=?", (collection_id,)).fetchone()
    if state is None or collection is None or state["generation"] != collection["generation"] or state["recipe"] != _RECIPE:
        answer = lexical(query, search_limit=limit, search_offset=offset, groups=query_groups)
        answer["topic_warning"] = "TOPIC_INDEX_UNAVAILABLE"
        return answer
    answer = lexical(query, search_limit=50, groups=query_groups)
    if answer["status"] != "ok":
        return answer
    lexical_documents = {row["registry_document_id"] for row in answer["results"]}
    seeds = list(dict.fromkeys(
        term for unit in [*_query_units(query), *(word for group in query_groups or () for word in group)]
        for term in _terms(unit)
    ))[:16]
    extra = []
    topics = []
    requested = set(document_ids) if document_ids is not None else None
    if packed is None:
        active_map = {identifier: entry.get("content_hash") for identifier, entry in _active_registry_entry_map(store).items()}
    else:
        active_map = dict(conn.execute(
            "SELECT registry_document_id,content_hash FROM documents WHERE collection_id=? AND status='active'",
            (collection_id,),
        ))
    active = {identifier: digest for identifier, digest in active_map.items() if requested is None or identifier in requested}
    metadata = {
        row["document_id"]: row for row in conn.execute(
            "SELECT document_id,authors_json,published_on FROM collection_topic_sources WHERE collection_id=?",
            (collection_id,),
        ) if row["document_id"] in active
    }

    def published_order(row):
        source = metadata.get(row["registry_document_id"])
        published = source["published_on"] if source is not None else None
        return -date.fromisoformat(published).toordinal() if published else 0

    for neighbor in _related_terms(conn, collection_id, seeds, active, filters)[:3]:
        term = neighbor["term"]
        candidate = lexical(term, search_limit=8)
        by_document = {}
        ranked = sorted(candidate.get("results", []), key=lambda row: (-row["score"], published_order(row)))
        for row in ranked:
            if row["registry_document_id"] not in lexical_documents:
                by_document.setdefault(row["registry_document_id"], row)
        for row in list(by_document.values())[:2]:
            extra.append({**row, "topic": {"term": term, "relation": "co_occurs_in_block",
                                           "witness_count": neighbor["witnesses"]}})
        topics.append(term)
    linked = dict.fromkeys(
        target["target_document_id"]
        for row in answer["results"][:3]
        for target in conn.execute(
            """SELECT refs.target_document_id FROM collection_topic_refs refs
                JOIN blocks ON blocks.rowid=refs.block_rowid
                WHERE blocks.collection_id=? AND blocks.registry_document_id=? AND blocks.block_id=?
                ORDER BY refs.target_document_id""",
            (collection_id, row["registry_document_id"], row["block_id"]),
        )
        if target["target_document_id"] in active
    )
    for document in list(linked)[:3]:
        for term in [*topics, *seeds][:3]:
            found = lexical(term, search_limit=1, only=[document]).get("results", [])
            if found:
                extra.append({**found[0], "topic": {"term": term, "relation": "explicit_ref"}})
                break

    merged = {}
    for row in [*answer["results"], *extra]:
        merged.setdefault((row["registry_document_id"], row["block_id"]), row)
    hashes = {
        (row["registry_document_id"], row["block_id"]): row["text_hash"]
        for row in conn.execute(
            """SELECT blocks.registry_document_id,blocks.block_id,MIN(terms.text_hash) AS text_hash
                 FROM json_each(?) chosen
                 JOIN blocks ON blocks.registry_document_id=json_extract(chosen.value,'$[0]')
                            AND blocks.block_id=json_extract(chosen.value,'$[1]')
                 JOIN collection_topic_terms terms ON terms.block_rowid=blocks.rowid
                WHERE blocks.collection_id=?
                GROUP BY blocks.registry_document_id,blocks.block_id""",
            (json.dumps(list(merged)), collection_id),
        )
    }
    documents = set()
    seen_hashes = set()
    seen_authors = set()
    gaps = set()
    owners = {}
    for (document, _), text_hash in sorted(hashes.items()):
        owners.setdefault(text_hash, document)
    first, remaining = [], []
    for key, row in merged.items():
        body_hash = hashes.get(key)
        duplicate = body_hash is not None and (body_hash in seen_hashes or owners[body_hash] != key[0])
        if duplicate:
            gaps.add("duplicate_source_content")
        if key[0] in documents or duplicate:
            remaining.append(row)
        else:
            first.append(row)
            documents.add(key[0])
            if body_hash is not None:
                seen_hashes.add(body_hash)
            if key[0] in metadata:
                authors = set(json.loads(metadata[key[0]]["authors_json"]))
                if authors & seen_authors:
                    gaps.add("shared_author")
                seen_authors.update(authors)
    ordered = first + remaining
    return {
        **answer,
        "results": ordered[offset:offset + limit],
        "has_more": offset + limit < len(ordered),
        "topic_candidate_sources": len(first),
        "topic_gaps": sorted(gaps),
        **({"topic_window_limited": True} if answer["has_more"] else {}),
    }
