"""Two-stage English reader with document-local contradiction checks."""

from __future__ import annotations

import json
import re
from copy import copy
from functools import lru_cache
from importlib.resources import files
from itertools import accumulate

from ._reading_features import Passage, analyze, relation, root, tokens
from ._answer_prose import _FORM, _NEG, _span, _terms
from .reading_index import EvidenceReader, NativeForest, PythonForest, ReadingIndex

_STATIC = (92, 95, 96, 97, 98, 103, 104, 117, 119, 122, 127, 128, 129, 69, 70, 101, 102)
_DYNAMIC = (23, 24, 30, 36, 37, 45, 63, 64, 105, 106, 111, 112, 115, 134, 135)
_LIMIT = 24


@lru_cache(maxsize=2)
def _models(native):
    config = json.loads(files("documa.collections").joinpath("cascade_profile.json").read_bytes())
    if tuple(config["columns"]) != _STATIC + _DYNAMIC:
        raise ValueError("Unexpected screen feature layout")
    cls = NativeForest if native and NativeForest else PythonForest

    def forest(label):
        return cls([[tuple(n) if isinstance(n, list) else float(n) for n in t] for t in config[label]])

    return forest("screen"), forest("gate"), config["cutoffs"]


def _screen(native):
    return _models(native)[0]


def _static(s, frequency):
    """Compute query-independent endpoint, name, number and boundary facts once."""
    t = s.classes
    n = len(t)
    names = list(accumulate((x in (11, 12) for x in t), initial=0))
    numbers = list(accumulate((x in (1, 2, 3) for x in t), initial=0))
    freq = [frequency.get(term, 0) for term in s.roots]
    prep = [relation(word) for word in s.forms]
    for a, b in s.spans:
        if a == b and t[a] == 4:
            continue
        end = b + 1
        size = end - a
        prev = t[a - 1] if a else 0
        nxt = t[end] if end < n else 0
        yield (
            a,
            b,
            (
                size,
                t[a],
                t[b],
                prev,
                nxt,
                s.boundary[a],
                s.boundary[end],
                (names[end] - names[a]) / size,
                (numbers[end] - numbers[a]) / size,
                t[a] == 2 or t[b] == 2,
                prev in (11, 12) and t[a] in (11, 12),
                nxt in (11, 12) and t[b] in (11, 12),
                s.words[b].endswith("%"),
                freq[a],
                freq[b],
                prep[a - 1] if a else 0,
                prep[end] if end < n else 0,
            ),
        )


def _project(q, ranked, static):
    positions = {term: i + 1 for i, term in reversed(list(enumerate(q.order)))}
    for rank, (score, s) in enumerate(ranked):
        common = (
            q.kind,
            q.head,
            rank,
            len(q.terms & s.content) / len(q.terms),
            len(q.pairs & s.pairs),
            ranked[0][0] - score,
        )
        near = [positions.get(term, 0) for term in s.roots]
        n = len(near)
        counts = [0]
        left = []
        right = [15] * (n + 1)
        last = -100
        for i, value in enumerate(near):
            left.append(min(15, i - last))
            counts.append(counts[-1] + bool(value))
            if value:
                last = i
        last = n + 100
        for i in range(n - 1, -1, -1):
            right[i] = min(15, last - i)
            if near[i]:
                last = i
        prev = [False] + [f in q.surface for f in s.forms] + [False]
        for a, b, base in static[s]:
            if near[a] or near[b]:
                if a == b or (b - a > 5 and s.classes[a] not in (11, 12)):
                    continue
            yield (
                rank,
                a,
                b,
                base
                + common
                + (
                    near[a],
                    near[b],
                    prev[a],
                    prev[b + 2],
                    left[a],
                    right[b],
                    counts[b + 1] - counts[a],
                    counts[a] - counts[max(0, a - 4)],
                    counts[min(n, b + 5)] - counts[b + 1],
                ),
            )


class Shortlist(Passage):
    """Read-only index. Query-local views never mutate shared source spans."""

    def __init__(self, passage, frequency, screen):
        self.lines = passage.lines
        self.postings = passage.postings
        self.static = {s: tuple(_static(s, frequency)) for s in self.lines}
        self.screen = screen

    def select(self, q):
        ranked = super().select(q)
        if sum(len(s.spans) for _, s in ranked) <= _LIMIT:
            return ranked
        choices = list(_project(q, ranked, self.static))
        if len(choices) <= _LIMIT:
            return ranked
        scores = self.screen.scores([row[3] for row in choices])
        keep = sorted(range(len(scores)), key=scores.__getitem__, reverse=True)[:_LIMIT]
        selected = [[] for _ in ranked]
        for i in sorted(keep):
            rank, a, b, _ = choices[i]
            selected[rank].append((a, b))
        views = []
        for (score, s), spans in zip(ranked, selected, strict=True):
            view = copy(s)
            view.spans = spans
            views.append((score, view))
        return views


_BREAK = re.compile(r"(?:;|\b(?:whereas|but|however|instead)\b|,\s+(?:while|although)\b)", re.I)
_DENIAL = re.compile(r"\b(?:no|not|never|neither|without|except|unlike|excluding)\b|n['’]t\b", re.I)
_BLOCK = re.compile(r"\b(?:may(?!\s+\d)|might|would|could|allegedly|hypothetically)\b", re.I)


def _contradiction(q, question, record):
    """Require compatible polarity and anchors in the clause actually cited."""
    c = record["citation"]
    quote = c["quote"]
    start = c["answer_start"] - c["start_char"]
    end = c["answer_end"] - c["start_char"]
    lo, hi = 0, len(quote)
    for boundary in _BREAK.finditer(quote):
        if boundary.end() <= start:
            lo = boundary.end()
        elif boundary.start() >= end:
            hi = boundary.start()
            break
        else:
            return "ambiguous_clause"
    clause = quote[lo:hi]
    text = {m[0].casefold() for m in tokens(clause)}
    terms = {root(w) for w in text}
    if bool(_DENIAL.search(question)) != bool(_DENIAL.search(clause)):
        return "polarity_mismatch"
    if _BLOCK.search(clause) and not _BLOCK.search(question):
        return "hypothetical"
    if q.modifiers - text or q.numbers - terms:
        return "missing_qualifier"
    if q.verbs and not q.verbs & terms and not q.alternatives & terms and not q.proper & terms:
        return "missing_predicate"
    if lo or hi < len(quote):
        other = {root(m[0].casefold()) for m in tokens(quote[:lo] + " " + quote[hi:])}
        if (q.proper - terms) & other or not q.terms & terms or (q.verbs & other and not q.verbs & terms):
            return "wrong_clause"
    if q.proper and not q.proper & terms and "context_citation" not in record:
        return "missing_entity"
    return None


def _literal(question, q, docs, scope, generation):
    """Only shortcut complete lexical bindings with an unambiguous source and slot."""
    form = _FORM.match(question)
    if not form or _NEG.search(question) or len(q.terms) < 2:
        return None
    tail = question[form.end() :].strip(" ?")
    terms = _terms(tail)
    if len(set(terms)) < 2:
        return None
    matches = {}
    for doc in scope:
        passage = docs.get(doc)
        if not passage:
            continue
        rows = min((passage.postings.get(w, ()) for w in sorted(q.terms)), key=len)
        for s in rows:
            if not q.terms.issubset(s.content) or _NEG.search(s.text) or _BREAK.search(s.text):
                continue
            if not set(terms).issubset(_terms(s.text)):
                continue
            for answer in _span(form[0].strip().lower(), tail, terms, s.text):
                if s.text.count(answer) == 1:
                    matches.setdefault(answer, s)
    if len(matches) != 1:
        return None
    answer, s = next(iter(matches.items()))
    doc, block, page = s.source
    start = s.start + s.text.index(answer)
    return {
        "status": "answered",
        "kind": "literal",
        "answer": answer,
        "generation": generation,
        "citation": {
            "document_id": doc,
            "source_block_id": block,
            "page": page,
            "start_char": s.start,
            "end_char": s.start + len(s.text),
            "quote": s.text,
            "answer_start": start,
            "answer_end": start + len(answer),
        },
    }


class ContrastReader(EvidenceReader):
    def __init__(self, policy="standard", *, native=True):
        super().__init__(policy, native=native)
        _, self.gate, cutoffs = _models(native)
        # The final clause checks also reject some candidates. Use the
        # threshold chosen on calibration articles, before blind evaluation.
        self.cutoffs = {**cutoffs, "0.9": cutoffs["0.87"]}

    def _one(self, question, scope, generation):
        q = analyze(question, self.links)
        if not q or not q.kind:
            return None
        result = super()._one(question, scope, generation)
        if self.policy != "cautious" and result and result.get("reason") == "insufficient_support":
            result = _literal(question, q, self.docs, scope, generation) or result
        if not result or result["status"] != "answered":
            return result
        reason = _contradiction(q, question, result)
        if reason:
            return {
                "status": "unknown",
                "reason": reason,
                "answer": "不知道",
                "generation": generation,
                "citation": None,
                "assessment": result.get("assessment", {"policy": self.policy}),
            }
        return result


class CascadeIndex(ReadingIndex):
    """Opt-in lexical screening and clause checking. The original ReadingIndex is unchanged."""

    def __init__(self, store, *, policy="standard", aliases=(), live_probe=True, native=True):
        screen = _screen(native)
        super().__init__(store, policy=policy, aliases=aliases, live_probe=live_probe, native=native)
        try:
            reader = ContrastReader(policy, native=native)
            reader.docs = {doc: Shortlist(p, reader.frequency, screen) for doc, p in self._prose.docs.items()}
            self._prose = reader
        except BaseException:
            self.close()
            raise
