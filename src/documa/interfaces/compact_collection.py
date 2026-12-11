"""Bounded, resumable batch retrieval over the existing collection index."""

from __future__ import annotations

import hashlib
from pathlib import Path
import re
import sqlite3
from typing import Any, Callable

from documa.collections.sqlite_index import collection_read_transaction, collection_snapshot, search_collection
from documa.collections.topics import search_collection_topics
from documa.core.ir import BlockType, DocumentIR
from documa.core.response_budget import fit_response, request_digest
from documa.core.search_filters import SearchFilterError
from documa.core.token_counting import TokenCounter
from documa.interfaces.citation import _resolve_block
from documa.interfaces.citation_fragments import _formula, _table_cell, _text
from documa.storage.continuation import open_cursor, seal_cursor

_BOUNDARY = re.compile(r"[。！？]|\n|[.!?](?=\s|$)")


def _error(code: str, message: str) -> dict[str, Any]:
    return {"status": "error", "code": code, "message": message}


def _sentences(raw: str):
    start = 0
    for end in [*(match.end() for match in _BOUNDARY.finditer(raw)), len(raw)]:
        unit = raw[start:end]
        quote = unit.strip()
        if quote and len(quote) <= 600:
            yield start + len(unit) - len(unit.lstrip()), quote
        start = end


def _units(question: dict[str, Any]) -> set[str]:
    terms = set(re.findall(r"\w[\w-]*", question.get("query", "").casefold()))
    for group in question.get("query_groups") or ():
        terms.update(part.casefold() for part in group)
    return terms


def _score(quote: str, terms: set[str]) -> int:
    lower = quote.casefold()
    return sum(term in lower for term in terms)


def _table_fragment(source, tables, terms):
    table = tables.get(source.id)
    rows = (table.rows if table else None) or source.metadata.get("table_rows")
    if not isinstance(rows, list) or len(rows) < 2 or not isinstance(rows[0], list):
        return {"state": "structure_unavailable"}, None, {}
    columns = rows[0]
    cells = (
        (_score(cell, terms) * 2 + _score(str(columns[column]), terms), row + 1, column + 1, cell)
        for row, values in enumerate(rows[1:101], 1) if isinstance(values, list)
        for column, cell in enumerate(values[: len(columns)])
        if isinstance(cell, str) and 0 < len(cell.strip()) <= 600
    )
    match = max(cells, key=lambda entry: entry[0], default=None)
    if not match or not match[0]:
        return {"state": "structure_unavailable"}, None, {}
    _, row, column, quote = match
    checked = _table_cell({"row": row, "column": column, "quote": quote}, [source], tables)
    headers = {"column_header": str(columns[column - 1])[:160]}
    if column > 1:
        headers["row_header"] = str(rows[row - 1][0])[:160]
    return checked, quote if checked["state"] == "verified" else None, headers


def _fragment(document: DocumentIR, block_id: str, terms: set[str]):
    resolved = _resolve_block(document, block_id)
    if resolved is None:
        return {"state": "missing_block"}, None, {}
    scope, block = resolved
    ids = set(block.source_block_ids) if scope == "document_block" else {block[1].id}
    sources = [source for page in document.pages for source in page.blocks if source.id in ids]
    tables = {table.block_id: table for table in document.tables}
    for source in sources:
        if source.type == BlockType.TABLE or source.id in tables:
            return _table_fragment(source, tables, terms)
        equation = source.metadata.get("equation")
        if isinstance(equation, dict) and equation.get("number"):
            quote = source.text.raw_text.strip() if source.text and equation.get("complete") is True else ""
            result = _formula({"formula_number": str(equation["number"]), **({"quote": quote} if quote else {})}, [source])
            return result, quote if result["state"] == "verified" else None, {}
    candidates = (
        (_score(quote, terms), source, start, quote)
        for source in sources if source.text
        for start, quote in _sentences(source.text.raw_text)
    )
    match = max(candidates, key=lambda entry: (entry[0], -len(entry[3])), default=None)
    if match is None or (terms and match[0] == 0):
        return {"state": "located"}, None, {}
    _, source, start, quote = match
    if re.fullmatch(r"\([A-Za-z]?\d+(?:[.-]\d+)*[A-Za-z]?\)", quote):
        return _formula({"formula_number": quote[1:-1]}, [source]), None, {}
    result = _text({"quote": quote, "start_char": start, "end_char": start + len(quote)}, [source])
    return result, quote if result["state"] == "verified" else None, {}


def _fill_quotes(payload, questions, load_document, counter, limit, truncated, *, load_blocks=None):
    documents = {}
    quotes = {}
    terms = {}
    needed = {}
    for ref in payload["evidence"]:
        needed.setdefault(ref["document_id"], []).append(ref["block_id"])
    for item, question in zip(payload["items"], questions, strict=True):
        for ref in item["refs"]:
            terms.setdefault(ref, set()).update(_units(question))
        for topic in item.get("topics", []):
            terms.setdefault(topic["ref"], set()).add(topic["term"])
    for ref in payload["evidence"]:
        doc_id = ref["document_id"]
        if doc_id not in documents:
            documents[doc_id] = (
                load_blocks(doc_id, needed[doc_id]) if load_blocks is not None else load_document(doc_id)
            )
        document = documents[doc_id]
        if isinstance(document, DocumentIR):
            checked, quote, headers = _fragment(document, ref["block_id"], terms[ref["id"]])
        else:
            checked, quote, headers = {"state": "source_unavailable"}, None, {}
        locator = checked.get("locator", {})
        fields = {name: locator[name] for name in ("source_block_id", "page", "row", "column") if name in locator}
        if "start_char" in locator and "end_char" in locator:
            fields["span"] = [locator["start_char"], locator["end_char"]]
        if quote is None:
            original = ref.copy()
            ref.update(fields, state=checked["state"])
            if fit_response(payload, counter, limit, truncated=truncated) is None:
                ref.clear()
                ref.update(original)
            continue
        original = ref.copy()
        quote_id = quotes.get(quote)
        if quote_id is None:
            quote_id = f"t{len(quotes) + 1}"
            payload["quotes"].append({"id": quote_id, "text": quote})
        ref.update(fields, **headers, state="verified", quote_id=quote_id, source_hash="sha256:" + hashlib.sha256(quote.encode("utf-8")).hexdigest())
        if fit_response(payload, counter, limit, truncated=truncated) is None:
            ref.clear()
            ref.update(original)
            if quote not in quotes:
                payload["quotes"].pop()
        else:
            quotes[quote] = quote_id


def compact_collection_batch(
    questions: list[dict[str, Any]],
    *,
    store: Path,
    collection_id: str,
    document_ids: list[str] | None,
    filters: dict[str, Any] | None,
    limit: int,
    include_evidence: bool,
    response_limit: int,
    cursor: str | None,
    counter: TokenCounter,
    load_document: Callable[[str], Any],
    route: str = "lexical",
    packed=None,
) -> dict[str, Any]:
    try:
        def read_snapshot():
            if packed is None:
                return collection_snapshot(store, collection_id), None
            with packed.connection() as connection:
                connection.execute("BEGIN")
                actual_collection, revision, key = packed.continuation_context(connection)
                if actual_collection != collection_id:
                    return None, None
                return (revision, actual_collection), key

        snapshot, cursor_key = read_snapshot()
        if snapshot is None:
            return _error("COLLECTION_INDEX_NOT_FOUND", "Build or refresh this collection before querying.")
        generation = request_digest(snapshot)[:24]
        request = request_digest([
            str(store) if packed is None else snapshot[0].partition(":")[0],
            collection_id, questions, document_ids, filters, limit, include_evidence, response_limit, route,
        ])
        offsets = [0] * len(questions)
        if cursor is not None:
            state = open_cursor(store, cursor, key=cursor_key)
            if state.get("v") != 1 or state.get("q") != request:
                return _error("INVALID_CURSOR", "Continue with the same collection and query parameters.")
            if state.get("g") != generation:
                return _error("STALE_CURSOR", "Collection data changed. Restart the query.")
            offsets = state["p"]

        results = []
        with (collection_read_transaction(store) if packed is None else packed.connection()) as connection:
            if packed is not None:
                connection.execute("BEGIN")
                actual_collection, revision, _ = packed.continuation_context(connection)
                if snapshot != (revision, actual_collection):
                    return _error("STALE_CURSOR", "Collection data changed. Restart the query.")
            for question, offset in zip(questions, offsets, strict=True):
                query = question.get("query", "")
                groups = question.get("query_groups")
                if not query.strip() and groups is None:
                    result = _error("QUESTION_QUERY_REQUIRED", "Provide query or query_groups.")
                elif route == "topics":
                    result = search_collection_topics(
                        connection, store, collection_id, query, limit=limit, offset=offset,
                        filters=filters, document_ids=document_ids, query_groups=groups, packed=packed,
                    )
                elif packed is not None:
                    result = packed.search_at(
                        connection, query=query, collection_id=collection_id, limit=limit, offset=offset,
                        filters=filters, document_ids=document_ids, allow_any_term=False, query_groups=groups,
                        stable_order=True, explain_groups=False, keep_duplicate_sources=True,
                    )
                else:
                    result = search_collection(
                        store, query, collection_id, limit=limit, offset=offset, filters=filters,
                        document_ids=document_ids, allow_any_term=False, query_groups=groups,
                        stable_order=True, explain_groups=False, keep_duplicate_sources=True,
                        _connection=connection,
                    )
                results.append(result)
        ordered = [
            (position, result["results"][depth])
            for depth in range(limit)
            for position, result in enumerate(results)
            if depth < len(result.get("results", []))
        ]
        cursors = {}

        def page(count: int):
            items = [{"question_id": question["question_id"], "refs": []} for question in questions]
            evidence = {}
            used = [0] * len(items)
            for position, row in ordered[:count]:
                key = (row["registry_document_id"], row["block_id"])
                if key not in evidence:
                    evidence[key] = {
                        "id": f"e{len(evidence) + 1}", "kind": "document",
                        "document_id": key[0], "block_id": key[1], "source": row["source_name"], "state": "located",
                        **({"page": row["page_refs"][0]} if row["page_refs"] else {}),
                    }
                items[position]["refs"].append(evidence[key]["id"])
                if "topic" in row:
                    items[position].setdefault("topics", []).append({"ref": evidence[key]["id"], **row["topic"]})
                used[position] += 1
            pending = []
            for index, (item, result) in enumerate(zip(items, results, strict=True)):
                if result["status"] == "error":
                    item.update(status="error", code=result.get("code", "COLLECTION_SEARCH_FAILED"))
                    continue
                if used[index] and "topic_candidate_sources" in result:
                    sources = result["topic_candidate_sources"]
                    item["coverage"] = {"candidate_sources": sources}
                    gaps = list(result.get("topic_gaps", []))
                    if sources < 2:
                        gaps.append("second_source_not_found")
                    if gaps:
                        item["coverage"]["gaps"] = gaps
                remaining = used[index] < len(result["results"]) or result["has_more"]
                item["status"] = (
                    "hits" if used[index] else "limited" if remaining else "hits" if offsets[index] else "no_hits"
                )
                if remaining:
                    item["has_more"] = True
                    pending.append(item["question_id"])
            payload = {
                "status": "partial" if pending else "ok",
                "snapshot": {"kind": "collection", "scope_id": collection_id, "generation": generation},
                "items": items, "evidence": list(evidence.values()), "quotes": [],
            }
            warnings = sorted({
                result["topic_warning"] for result in results if "topic_warning" in result
            })
            if warnings:
                payload["warnings"] = [{"code": code} for code in warnings]
            if any(result.get("topic_window_limited") for result in results):
                payload.setdefault("warnings", []).append({"code": "TOPIC_CANDIDATE_WINDOW_LIMITED"})
            if pending and count:
                next_offsets = tuple(old + delta for old, delta in zip(offsets, used, strict=True))
                if next_offsets not in cursors:
                    cursors[next_offsets] = seal_cursor(
                        store, {"v": 1, "g": generation, "q": request, "p": next_offsets}, key=cursor_key,
                    )
                payload["continuation"] = {"cursor": cursors[next_offsets], "question_ids": pending}
            return payload, bool(pending)

        payload, truncated = page(0)
        essential = fit_response(payload, counter, response_limit, truncated=truncated)
        if essential is None:
            return _error("RESPONSE_BUDGET_TOO_SMALL", "Ask fewer questions or increase the response budget.")
        nav_limit = response_limit
        if include_evidence:
            nav_limit = essential["budget"]["used"] + int((response_limit - essential["budget"]["used"]) * 0.35)
        low, high = 0, len(ordered)
        full, limited = page(high)
        if fit_response(full, counter, nav_limit, truncated=limited) is not None:
            low = high
        while low < high:
            midpoint = (low + high + 1) // 2
            current, limited = page(midpoint)
            if fit_response(current, counter, nav_limit, truncated=limited) is None:
                high = midpoint - 1
            else:
                low = midpoint
        if low == 0 and ordered:
            current, limited = page(1)
            if fit_response(current, counter, response_limit, truncated=limited) is None:
                return _error("RESPONSE_BUDGET_TOO_SMALL", "Ask fewer questions or increase the response budget.")
            low = 1
        payload, truncated = page(low)
        if include_evidence:
            _fill_quotes(
                payload, questions, load_document, counter, response_limit, truncated,
                load_blocks=packed.read_document if packed is not None else None,
            )
        if snapshot != read_snapshot()[0]:
            return _error("STALE_CURSOR", "Collection data changed. Restart the query.")
    except SearchFilterError as exc:
        return _error(exc.code, str(exc))
    except ValueError:
        return _error("INVALID_CURSOR" if cursor is not None else "COLLECTION_BATCH_FAILED", "Unable to load this batch.")
    except (OSError, sqlite3.Error):
        return _error("COLLECTION_BATCH_FAILED", "Unable to read the collection snapshot.")
    return fit_response(payload, counter, response_limit, truncated=truncated) or _error(
        "RESPONSE_BUDGET_TOO_SMALL", "Ask fewer questions or increase the response budget."
    )
