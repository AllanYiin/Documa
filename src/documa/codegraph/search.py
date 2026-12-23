"""Deterministic lexical entry ranking for repository exploration."""

from __future__ import annotations

import math
import re
import sqlite3
from collections import defaultdict


_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z\d])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_WORDS = re.compile(r"[^\W_]+", re.UNICODE)
_STOP_WORDS = frozenset("a an and are by does for from how in is of on or that the to use what where which with".split())
_SUPPORTING_PATHS = {"tests", "examples", "fixtures", "tools", "scripts"}
_SUPPORTING_TERMS = _SUPPORTING_PATHS | {"test", "example", "fixture", "tool", "script", "benchmark"}
_DOCUMENT_TERMS = {"doc", "docs", "document", "documented", "documentation", "spec", "adr", "rfc", "guide", "why"}


def _terms(text: str) -> set[str]:
    split = _CAMEL_BOUNDARY.sub(" ", text)
    terms = {word.casefold() for word in _WORDS.findall(split) if len(word) > 1}
    terms.update(word.casefold() for word in _WORDS.findall(text) if len(word) > 1)
    return terms - _STOP_WORDS


class EntryIndex:
    """Field-weighted lexical postings for one immutable set of graph nodes."""

    def __init__(self, connection: sqlite3.Connection):
        self.rows: list[tuple[str, str, int, bool, bool, tuple[str, str, str]]] = []
        self.by_path: dict[str, list[int]] = defaultdict(list)
        self.postings: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for row in connection.execute("""
            SELECT node_id,kind,qualified_name,display_name,source_locator,start_line,signature,summary,docstring
            FROM nodes WHERE source_locator IS NOT NULL AND kind != 'workspace'
        """):
            locator = row["source_locator"]
            index = len(self.rows)
            self.rows.append((
                row["node_id"], locator, row["start_line"] or 0,
                bool(set(locator.split("/")[:-1]) & _SUPPORTING_PATHS),
                row["kind"] == "document_block",
                (locator.casefold(), row["qualified_name"].casefold(), row["display_name"].casefold()),
            ))
            self.by_path[locator].append(index)
            scores: dict[str, int] = {}
            for field, weight in (
                ("display_name", 7), ("qualified_name", 5), ("source_locator", 4),
                ("signature", 4), ("summary", 2), ("docstring", 1),
            ):
                for term in _terms(row[field] or ""):
                    scores.setdefault(term, weight)
            for term, weight in scores.items():
                self.postings[term].append((index, weight))

    def rank(
        self, query: str, *, limit: int, scoped_paths: set[str] | None = None,
        preferred_paths: set[str] | None = None,
    ) -> list[str]:
        terms = _terms(query)
        query_path = query.strip().replace("\\", "/").casefold()
        asks_for_supporting_code = bool(terms & _SUPPORTING_TERMS)
        asks_for_documentation = bool(terms & _DOCUMENT_TERMS)
        matches: dict[int, list[float]] = defaultdict(list)
        for term in sorted(terms):
            posting = self.postings.get(term, [])
            if scoped_paths is not None:
                posting = [(i, w) for i, w in posting if self.rows[i][1] in scoped_paths]
            if posting:
                denominator = 1 + math.log(len(posting))
                for i, weight in posting:
                    matches[i].append(weight / denominator)
        for path in preferred_paths or ():
            if scoped_paths is None or path in scoped_paths:
                for i in self.by_path.get(path, ()):
                    matches.setdefault(i, [])

        def rank_key(i: int) -> tuple:
            node_id, locator, line, supporting, document, names = self.rows[i]
            score = sum(matches[i])
            if supporting and not asks_for_supporting_code:
                score *= 0.55
            if document:
                score *= 1.45 if asks_for_documentation else 0.65
            preferred = bool(preferred_paths and locator in preferred_paths)
            return (query_path not in names, not preferred, -score, -len(matches[i]), locator, line, node_id)

        entries: list[str] = []
        secondary: list[str] = []
        seen_paths: set[str] = set()
        for i in sorted(matches, key=rank_key):
            node_id, locator = self.rows[i][:2]
            if locator in seen_paths:
                secondary.append(node_id)
            else:
                seen_paths.add(locator)
                entries.append(node_id)
                if len(entries) == limit:
                    break
        return (entries + secondary)[:limit]


# Publish only complete, read-only postings. Keep at most one generation and
# no connections, source bodies, query strings or responses between calls.
_last_index: tuple[tuple, EntryIndex] | None = None


def rank_entries(
    connection: sqlite3.Connection,
    query: str,
    *,
    limit: int,
    scoped_paths: set[str] | None = None,
    preferred_paths: set[str] | None = None,
) -> list[str]:
    global _last_index
    if not query.strip() and not preferred_paths:
        return []
    path = connection.execute("PRAGMA database_list").fetchone()[2]
    version = tuple(tuple(row) for row in connection.execute(
        "SELECT key,value FROM metadata WHERE key IN ('workspace_id','active_generation','updated_at') ORDER BY key"
    ))
    key = (path, version)
    current = _last_index
    if path and len(version) == 3 and current and current[0] == key:
        index = current[1]
    else:
        index = EntryIndex(connection)
        if path and len(version) == 3:
            _last_index = key, index
    return index.rank(query, limit=limit, scoped_paths=scoped_paths, preferred_paths=preferred_paths)
