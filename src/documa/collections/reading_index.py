"""Opt-in extractive reading over the existing exact fact and citation contracts."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from functools import lru_cache
from importlib.resources import files

from documa.collections._reading_features import Passage, analyze, examples
from documa.collections.answer_index import FactIndex, extract
from documa.collections.collection_store import (
    CollectionStore,
    CollectionStoreError,
    _header,
    _identity_generation,
)
from documa.core.serialization import block_from_plain_data

try:
    from ._reading_native import Forest as NativeForest
except ImportError:
    NativeForest = None


class PythonForest:
    def __init__(self, trees):
        self.trees = trees

    def scores(self, rows):
        results = []
        for row in rows:
            score = 0.0
            for tree in self.trees:
                node = tree[0]
                while isinstance(node, tuple):
                    col, bound, left, right = node
                    node = tree[left if row[col] <= bound else right]
                score += node
            results.append(score)
        return results


@lru_cache(maxsize=2)
def profile(native=True):
    # Trusted package resource only. No pickle, runtime downloads or generated code.
    payload = json.loads(files("documa.collections").joinpath("reading_profile.json").read_bytes())
    if payload["version"] != 2:
        raise ValueError("Unsupported reading profile")
    forest = NativeForest if native and NativeForest else PythonForest

    def compile_trees(name):
        trees = []
        for nodes in payload[name]:
            trees.append([tuple(n) if isinstance(n, list) else float(n) for n in nodes])
        return forest(trees)

    return (
        compile_trees("ranker"),
        compile_trees("gate"),
        payload["links"],
        payload["frequency"],
        {name: point["cutoff"] for name, point in payload["curve"].items()},
    )


_POLICIES = {"coverage": "0.8", "standard": "0.9", "cautious": "0.99"}
_ENGLISH = re.compile(r"\b(?:who|whose|what|where|when|which|why|how|whom)\b", re.I)
_PARTS = re.compile(r"(?:\?\s+|,?\s+and\s+)(?=(?:who|what|where|when|which|why|how)\b)", re.I)


class EvidenceReader:
    """The same add/find interface as the original sentence index."""

    def __init__(self, policy="standard", *, native=True):
        if policy not in _POLICIES:
            raise ValueError("Choose standard, coverage or cautious")
        self.ranker, self.gate, self.links, self.frequency, self.cutoffs = profile(native)
        self.policy = policy
        self.docs = defaultdict(Passage)

    def add(self, doc, block):
        order = block.metadata.get("reading_order")
        if (
            isinstance(order, dict)
            and order.get("rule") == "fallback_row_major"
            and "\n" in block.text.raw_text
        ):
            return
        self.docs[doc].add((doc, block.id, block.page_number), block.text.raw_text)

    def find(self, question, scope, generation):
        if not _ENGLISH.search(question):
            return None
        parts = _PARTS.split(question.strip())
        if len(parts) > 1:
            results = [self._one(part, scope, generation) for part in parts]
            if not all(r and r["status"] == "answered" for r in results):
                return {
                    "status": "unknown",
                    "reason": "incomplete_evidence",
                    "answer": "不知道",
                    "citation": None,
                    "generation": generation,
                }
            return {
                "status": "answered",
                "answer": " / ".join(r["answer"] for r in results),
                "kind": "compound",
                "generation": generation,
                "citation": results[0]["citation"],
                "parts": results,
            }
        return self._one(question, scope, generation)

    def _one(self, question, scope, generation):
        q = analyze(question, self.links)
        if q is None or not q.kind:
            return None
        best = None
        distinct = set()
        for doc in dict.fromkeys(scope):
            passage = self.docs.get(doc)
            if not passage:
                continue
            candidates = list(examples(q, passage.select(q), self.frequency))
            if not candidates:
                continue
            scores = self.ranker.scores([row[3] for row in candidates])
            top = max(scores)
            i = scores.index(top)
            sentence, a, b, features = candidates[i]
            scores[i] = -float("inf")
            margin = top - (max(scores) if len(scores) > 1 else -30)
            support = self.gate.scores([[*features, top, margin, min(len(scores), 500)]])[0]
            answer = sentence.span(a, b)
            if support > self.cutoffs[_POLICIES[self.policy]]:
                distinct.add(answer.casefold())
            if best is None or support > best[0]:
                best = (support, sentence, a, b, answer)
        if best is None:
            return {
                "status": "unknown",
                "reason": "no_candidate",
                "answer": "不知道",
                "citation": None,
                "generation": generation,
            }
        support, sentence, a, b, answer = best
        assessment = {"policy": self.policy, "support_margin": round(support, 7)}
        # A name can co-occur with the subject without playing the role asked
        # for. A nearby antecedent may supply a subject, never the predicate.
        predicate_missing = (
            q.verbs
            and not (q.verbs & sentence.content)
            and not any(sentence.content.intersection(self.links.get(v, ())) for v in q.verbs)
        )
        if (
            q.numbers - sentence.content
            or (q.neg and not sentence.neg)
            or (q.kind in (1, 11) and predicate_missing)
        ):
            return {
                "status": "unknown",
                "reason": "missing_constraint",
                "answer": "不知道",
                "citation": None,
                "generation": generation,
                "assessment": assessment,
            }
        if len(distinct) != 1:
            return {
                "status": "unknown",
                "reason": "conflict" if distinct else "insufficient_support",
                "answer": "不知道",
                "citation": None,
                "generation": generation,
                "assessment": assessment,
            }
        doc, block, page = sentence.source
        start = sentence.start
        context = sentence.previous
        # A preceding sentence is shown as context, never silently substituted for a pronoun.
        citation = {
            "document_id": doc,
            "source_block_id": block,
            "page": page,
            "start_char": start,
            "end_char": start + len(sentence.text),
            "quote": sentence.text,
            "answer_start": start + sentence.prefix[a],
            "answer_end": start + sentence.ends[b],
        }
        result = {
            "status": "answered",
            "kind": "extractive",
            "answer": answer,
            "generation": generation,
            "citation": citation,
            "assessment": assessment,
        }
        if context and (q.terms - sentence.content) & context.content:
            result["context_citation"] = {
                "document_id": doc,
                "source_block_id": block,
                "page": page,
                "start_char": context.start,
                "end_char": context.start + len(context.text),
                "quote": context.text,
            }
        return result


class ReadingIndex(FactIndex):
    """Use calibrated English prose selection after exact fact resolution.

    Existing FactIndex users retain their original behaviour. Rebuild when
    stale, and use a context manager to release Windows revision handles.
    """

    def __init__(
        self, store: CollectionStore, *, policy="standard", aliases=(), live_probe=True, native=True
    ):
        reader = EvidenceReader(policy, native=native)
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
                """):
                    data = json.loads(payload)
                    data.pop("spans", None)
                    block = block_from_plain_data(data)
                    # Reuse the source quality checks; extraction adds the block before yielding facts.
                    next(extract(doc, block, self.lex, prose=reader), None)
            self._prose = reader
        except BaseException:
            self.close()
            raise
