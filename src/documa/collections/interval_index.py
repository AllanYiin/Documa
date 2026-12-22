"""Optional English extractive reader with event postings and learned interval boundaries."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files
import json
import re
from typing import Any

from documa.collections._interval_terms import query, tokenize
from documa.collections._reading_features import root, tokens
from documa.collections.answer_index import FactIndex, extract
from documa.collections.collection_store import (
    CollectionStore,
    CollectionStoreError,
    _header,
    _identity_generation,
)
from documa.core.serialization import block_from_plain_data

try:
    from ._intervals import Engine, Passage
except ImportError:
    Engine = Passage = None


@lru_cache(maxsize=1)
def _engine():
    if Engine is None:
        raise RuntimeError("IntervalIndex requires the optional documa.collections._intervals Rust extension")
    return Engine(files("documa.collections").joinpath("interval_profile.json").read_text(encoding="utf-8"))


@dataclass(slots=True)
class Source:
    key: str
    page: int
    text: str
    offsets: list[tuple[int, int]]

    def bounds(self, start, end):
        return self.offsets[start][0], self.offsets[end][1]


def _consistent(terms, answer, citation):
    """Mandatory names and numeric constraints cannot be supplied by loose lexical links."""
    ordered, surface, _, names, _, kind, _, negative, _ = terms
    if kind in (1, 3, 11) and re.fullmatch(r"[\d,.\s%]+", answer):
        return False
    source = {m[0].casefold() for m in tokens(citation["quote"])}
    anchors = {root(s) for s in source}
    if not anchors.intersection(ordered) or (names and not names.intersection(anchors)):
        return False
    if any(s[0].isdigit() and s not in source for s in surface):
        return False
    if negative and not any(
        s in source
        for s in (
            "not",
            "no",
            "never",
            "without",
            "neither",
            "except",
            "excluding",
            "unlike",
            "nor",
            "lack",
            "failed",
        )
    ):
        return False
    return True


class IntervalReader:
    """Store source text once, mapping every native token back to raw character offsets."""

    engine_factory = staticmethod(_engine)
    answer_kind = "interval"

    def __init__(self):
        self.engine = self.engine_factory()
        self.docs = {}
        self.sources = defaultdict(list)

    def add(self, doc, block):
        order = block.metadata.get("reading_order")
        if (
            isinstance(order, dict)
            and order.get("rule") == "fallback_row_major"
            and "\n" in block.text.raw_text
        ):
            return
        raw = block.text.raw_text
        words, offsets = tokenize(raw)
        if not words:
            return
        self.sources[doc].append(Source(block.id, block.page_number, raw, offsets))
        self.docs.setdefault(doc, []).append(words)

    def finish(self):
        for doc, blocks in self.docs.items():
            self.docs[doc] = Passage(blocks)

    def locate(self, doc, interval):
        i, a, b, first, last = interval
        source = self.sources[doc][i]
        start, end = source.bounds(a, b)
        left, right = source.bounds(first, last)
        return source.text[start:end], {
            "document_id": doc,
            "source_block_id": source.key,
            "page": source.page,
            "quote": source.text[left:right],
            "start_char": left,
            "end_char": right,
            "answer_start": start,
            "answer_end": end,
        }

    def inspect(self, doc, question):
        """Return locations in actual scoring order before the support gate. Never uses gold labels."""
        terms = query(question)
        if not terms or doc not in self.docs:
            return []
        _, _, _, spans = self.engine.infer(self.docs[doc], terms, True)
        results = []
        for i, start, end, _, _ in spans:
            source = self.sources[doc][i]
            results.append((source.key, *source.bounds(start, end)))
        return results

    def find(self, question, scope, generation):
        if not re.search("[A-Za-z]", question):
            return None
        terms = query(question)
        if not terms:
            return None
        supported = {}
        total = 0
        for doc in dict.fromkeys(scope):
            if doc not in self.docs:
                continue
            best, margin, count, _ = self.engine.infer(self.docs[doc], terms, False)
            total += count
            if best is None or margin <= 0:
                continue
            answer, citation = self.locate(doc, best)
            if not answer or not _consistent(terms, answer, citation):
                continue
            key = " ".join(answer.casefold().split())
            if key not in supported or margin > supported[key][0]:
                supported[key] = (margin, answer, citation)
        if len(supported) != 1:
            return {
                "status": "unknown",
                "answer": "不知道",
                "generation": generation,
                "citation": None,
                "reason": "conflict" if supported else "insufficient_support" if total else "no_candidate",
            }
        margin, answer, citation = next(iter(supported.values()))
        return {
            "status": "answered",
            "answer": answer,
            "kind": self.answer_kind,
            "generation": generation,
            "assessment": {"support_margin": round(margin, 6), "candidates": total},
            "citation": citation,
        }


class IntervalIndex(FactIndex):
    """V6 is opt-in. The original fact, scope and live revision checks remain authoritative."""

    reader_type = IntervalReader

    def __init__(self, store: CollectionStore, *, aliases=(), live_probe=True):
        reader = self.reader_type()
        super().__init__(store, aliases=aliases, live_probe=live_probe)
        try:
            with store.connection() as conn:
                conn.execute("BEGIN")
                if _identity_generation(conn, _header(conn)) != self.generation:
                    raise CollectionStoreError(
                        "COLLECTION_SOURCE_CHANGED", "Collection changed during indexing"
                    )
                for doc, payload in conn.execute("""
                    SELECT document_id,payload FROM packed_documents JOIN packed_fragments USING(document_id,revision)
                    WHERE status='active' AND kind='page_blocks' AND identity IS NOT NULL
                    ORDER BY document_id,owner,ordinal
                """):
                    data = json.loads(payload)
                    data.pop("spans", None)
                    # Reuse the same source eligibility checks as the previous reader.
                    next(extract(doc, block_from_plain_data(data), self.lex, prose=reader), None)
            reader.finish()
            self._prose = reader
        except BaseException:
            self.close()
            raise

    def candidates(self, question: str, document_id: str) -> dict[str, Any]:
        """Diagnostics for one explicitly scoped document. Locations are not answers."""
        if not isinstance(document_id, str) or document_id not in self.documents:
            return {"status": "error", "code": "invalid_scope"}
        if not isinstance(question, str) or not question.strip() or len(question) > 240:
            return {"status": "error", "code": "invalid_question"}
        with self.store.connection(reuse=True) as conn:
            conn.execute("BEGIN")
            if _identity_generation(conn, _header(conn)) != self.generation:
                return {"status": "error", "code": "stale_index"}
            return {
                "status": "ok",
                "generation": self.generation,
                "document_id": document_id,
                "locations": self._prose.inspect(document_id, question),
            }
