"""Conservative span extraction from prose. No scores or nearest neighbours."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

_TOKEN = re.compile(r"[^\W_]+(?:[-'][^\W_]+)*")
_SENTENCE = re.compile(r"[^.!?。！？\n]+(?:[.!?。！？]|$)")
_STOP = frozenset("the a an was were is are do did does in at for of to on by from has had have".split())
_NEG = re.compile(
    r"\b(?:not|no|never|without|except|neither|instead|before|after|unlike|could|would|may|might|possibly|allegedly|if)\b",
    re.I,
)
_FORM = re.compile(
    r"^(?:(?:in |during )?(?:what|which) (?:year|city|country|town|state)|when|how many|where|who|what|which)\s+",
    re.I,
)
_YEAR = re.compile(r"\b(?:1\d{3}|20\d{2}|[1-9]\d{2})\b")
_DATE = re.compile(
    r"\b(?:(?:\d{1,2} )?(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sept(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?) (?:\d{1,2},? )?)?(?:1\d{3}|20\d{2}|[1-9]\d{2})\b"
)
_COUNT = re.compile(
    r"\b(?:\d+(?:[.,]\d+)*(?: (?:million|billion|thousand))?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|dozen|hundreds|thousands)\b",
    re.I,
)
_NAME = r"(?:[A-Z][\w'-]+)(?: (?:of |the |de |and )?[A-Z][\w'-]+){0,6}"
_PROPER = re.compile(_NAME)
_LOCATION = re.compile(r"\b(?:in|at|near|from|to|into) (?:the )?(" + _NAME + r")")
_IRREGULAR = {
    "built": "build",
    "made": "make",
    "gave": "give",
    "wrote": "write",
    "written": "write",
    "won": "win",
    "held": "hold",
    "began": "begin",
    "became": "become",
    "led": "lead",
    "took": "take",
    "taught": "teach",
    "known": "know",
    "born": "birth",
    "sold": "sell",
    "lost": "lose",
}


def _word(s):
    word = s.casefold().removesuffix("'s")
    if word in _IRREGULAR:
        return _IRREGULAR[word]
    if len(word) > 4 and word.isascii():
        if word.endswith("ies"):
            return word[:-3] + "y"
        if word.endswith("ed"):
            word = word[:-2]
        elif word.endswith("s") and not word.endswith(("ss", "us", "is")):
            word = word[:-1]
        if len(word) > 4:
            word = word.removesuffix("e")
    return word


def _terms(text):
    return tuple(w for token in _TOKEN.findall(text) if (w := _word(token)) not in _STOP)


@dataclass(slots=True, frozen=True)
class Sentence:
    doc: str
    block: str
    page: int
    start: int
    text: str


def _span(kind, tail, terms, text):
    if kind == "when" or kind.endswith("year"):
        if re.search(r"\b(?:until|since|between|during|through|to)\s+\d{3,4}\b", text, re.I):
            return
        for m in (_DATE if kind == "when" else _YEAR).finditer(text):
            if m[0] not in tail and re.search(
                r"(?:^|\b(?:in|on|by|during|of) |, )$", text[: m.start()], re.I
            ):
                yield m[0]
        return
    if kind == "how many":
        for m in _COUNT.finditer(text):
            nearby = _terms(text[m.end() : m.end() + 90])
            if nearby and terms[0] == nearby[0] and m[0].casefold() not in tail.casefold():
                yield m[0]
        return
    if kind == "where" or kind.endswith((" city", " town", " country", " state")):
        for m in _LOCATION.finditer(text):
            if not set(_terms(m[1])).intersection(terms):
                yield m[1]
        return
    # Ask for the subject of an explicit predicate, its passive agent, or
    # a named complement. Do not select an arbitrary person in the same sentence.
    for m in _PROPER.finditer(text):
        name = m[0].removeprefix("The ")
        names = _terms(name)
        if not names or set(names).intersection(terms):
            continue
        before, after = text[: m.start()], text[m.end() :]
        if re.search(r"\bby $", before) and re.search(r"\bby\b", tail, re.I):
            yield name
        elif (
            before.lower().startswith(("in ", "on "))
            and before.rstrip().endswith(",")
            and _terms(after)[: len(terms)] == terms
        ):
            yield name
        elif not before.strip() and _terms(after)[: len(terms)] == terms:
            yield name
        elif (
            re.search(r"\b(?:is|was|called|named|known as|became) $", before)
            and _terms(before)[-len(terms) :] == terms
        ):
            yield name


class ProseIndex:
    """Inverted sentence index scoped to one document per posting."""

    def __init__(self):
        self.postings = defaultdict(list)

    def add(self, doc, block):
        raw = block.text.raw_text
        for match in _SENTENCE.finditer(raw):
            sentence = match[0].strip()
            if not 10 <= len(sentence) <= 640 or sentence.endswith("?") or _NEG.search(sentence):
                continue
            if not re.search("[a-zA-Z]", sentence):
                continue
            start = match.start() + len(match[0]) - len(match[0].lstrip())
            record = Sentence(doc, block.id, block.page_number, start, sentence)
            for word in set(_terms(sentence)):
                self.postings[doc, word].append(record)

    def find(self, question, scope, generation):
        form = _FORM.match(question)
        if not form or _NEG.search(question):
            return None
        kind = form[0].strip().lower()
        tail = question[form.end() :].strip(" ?")
        terms = _terms(tail)
        if len(set(terms)) < 2 or len(terms) > 16:
            return None
        candidates = {}
        for doc in scope:
            rows = sorted((self.postings.get((doc, w), ()) for w in set(terms)), key=len)
            if not rows[0]:
                continue
            common = set(rows[0]).intersection(*rows[1:])
            for record in rows[0]:
                if record not in common:
                    continue
                for value in _span(kind, tail, terms, record.text):
                    candidates.setdefault(value, record)
        if not candidates:
            return None
        if len(candidates) > 1:
            return {
                "status": "unknown",
                "reason": "conflict",
                "answer": "不知道",
                "citation": None,
                "generation": generation,
            }
        answer, record = next(iter(candidates.items()))
        return {
            "status": "answered",
            "kind": "span",
            "answer": answer,
            "generation": generation,
            "citation": {
                "document_id": record.doc,
                "source_block_id": record.block,
                "page": record.page,
                "start_char": record.start,
                "end_char": record.start + len(record.text),
                "quote": record.text,
            },
        }
