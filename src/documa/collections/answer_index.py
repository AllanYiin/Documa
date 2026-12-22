"""Opt-in extractive question answering over a packed Collection. No changes to the IR or on-disk format."""

from __future__ import annotations

import json
import re
from contextlib import contextmanager
from dataclasses import dataclass, replace
from types import MappingProxyType

from documa.collections.collection_store import CollectionStore, _header, _identity_generation
from ._answer_revision import RevisionProbe
from ._answer_prose import ProseIndex
from ._answer_rules import DEFAULT, NUMBER, Lexicon, Plan, calculate, material, plan
from documa.core.ir import BlockIR, BlockType, Confidence
from documa.core.serialization import block_from_plain_data

_ACRONYM = re.compile(r"\(([A-Z]{2,8})\)")
_WORD = re.compile(r"[a-zA-Z]+")
_DIRECT = re.compile(
    r"(?:(?i:what does) ([A-Z]{2,8}) (?i:stand for)|"
    r"([A-Z]{2,8})\s*的(?:英文)?(?:全名|全稱|全称)是什麼|"
    r"(?i:expand|what is the full form of) ([A-Z]{2,8})|"
    r"(.+?)\s*的(?:英文)?(?:縮寫|缩写)(?:是什麼|為何|是什么)|"
    r"(.+?)\s*(?:的值)?(?:是多少|為多少|为多少)|"
    r"(?i:what is the value of |give me the )(.+?)|"
    r"([A-Z]{2,8})\s*(?:代表什麼|代表什么|是什麼的縮寫)|"
    r"(?:文中)?用哪個符號表示(.+?)|"
    r"(.+?)(?:用什麼符號表示|的符號為何|的符號是什麼|的符号是什么)|"
    r"(?i:which symbol denotes the )(.+?))[?？]?"
)
_ZH = r"[\u3400-\u9fff]{2,25}"
_EN = r"[A-Za-z][A-Za-z-]*(?: [A-Za-z][A-Za-z-]*){0,8}"
_GLOSS = re.compile(
    rf"(?m)^(?:(?:術語|术语|Term)[：:][ \t]*)?(?:({_ZH})[ \t]*[（(]({_EN})[）)]|"
    rf"({_EN})[ \t]*[（(]({_ZH})[）)])[ \t]*\r?$"
)
_AKA = re.compile(
    rf"(?m)^(?:({_EN}) (?:is also known as|is abbreviated as|is denoted by) ({_EN})"
    rf"|({_ZH})(?:又稱|亦稱|簡稱|又称|简称)({_ZH}))[.。]?\r?$"
)
_LABEL = r"[^\W\d_][\wµΩ°.-]*(?: [\wµΩ°.-]+){0,9}"
_FIELD = re.compile(rf"(?P<label>{_LABEL})[ \t]*[=：:][ \t]*(?P<value>{NUMBER})")
_FAQ = re.compile(r"(?:Q|問)[:：][ \t]*([^\r\n]{1,240})\r?\n(?:A|答)[:：][ \t]*([^\r\n]{1,600})")
_CAUTION = re.compile(
    r"\b(?:not|never|no|incorrect|wrong|false|if|hypothetical|obsolete|formerly|excluding)\b"
    r"|不是|並非|錯誤|假設|舊版|不適用|[?？]",
    re.IGNORECASE,
)

_SYMBOL = re.compile(
    r"\b(?:where|and|Here) (?P<symbol>[A-Za-zα-ωΑ-Ω]\w{0,11}) (?:is|denotes|represents) (?:the )?"
    r"(?P<term>[\w-]+(?: [\w-]+){0,12}?)(?=[.,;:]|\s+and \w+ (?:is|denotes|represents) |$)"
)
_CN_SYMBOL = re.compile(
    r"(?:其中|式中|^|[，；])\s*([A-Za-zα-ωΑ-Ω]\w{0,11})\s*(?:表示|代表|為)([\u3400-\u9fff]{2,28})(?=[。，；]|$)"
)
_METHOD = re.compile(
    r"\b(?:proposes?|presents?|introduces?) (?:an? |the )?([\w-]+(?: [\w-]+){0,6} (?:algorithm|method|model)) "
    r"(?:is )?based on ([\w-]+(?: [\w-]+){0,5}?)(?=[.,;:]| to(?:\s|obtain)|$)"
)
_CAUSE = re.compile(
    r"\b(?:exhibit[s]?|show[s]?|experience[s]?) (?:a |an )?([^,.;]{2,68}?) due\s*to "
    r"([\w-]+(?: [\w-]+){0,5}?)(?: between [^,.;]{1,115})?, (?:thus |thereby )?leading to\s*"
    r"([^,.;]{2,100}?) even with (?:the )?([^,.;]{2,75})(?=[.;]|$)"
)
_DIRECT_CAUSE = re.compile(
    r"(?:^|(?<=[.。])\s*)(?:([\w-]+(?: [\w-]+){0,8}) causes? ([\w-]+(?: [\w-]+){0,8})"
    r"|(?:由於|由于)([\u3400-\u9fff]{2,24})[，,](?:導致|导致)([\u3400-\u9fff]{2,24}))(?=[.。]|$)"
)


def _relations(raw, lex):
    if " is " in raw or " denotes " in raw or " represents " in raw:
        for m in _SYMBOL.finditer(raw):
            if len(m[1]) > 6 or m[1].lower() in {
                "it",
                "that",
                "which",
                "he",
                "she",
                "this",
                "one",
                "there",
                "also",
            }:
                continue
            if m[0].startswith("and ") and "where " not in raw[: m.start()].split(".")[-1]:
                continue
            if " is " in m[0] and " is the " not in m[0]:
                continue
            yield "symbol", lex.key(m[2]), m[1], m.start(1), m.end(), ""
    if any(w in raw for w in ("表示", "代表", "為")):
        for m in _CN_SYMBOL.finditer(raw):
            yield "symbol", lex.key(m[2]), m[1], m.start(1), m.end(), ""
    if "based on" in raw:
        for m in _METHOD.finditer(raw):
            yield "method", lex.key(m[1]), m[2], m.start(), m.end(), ""
    if "leading to" in raw:
        for m in _CAUSE.finditer(raw):
            yield "cause", lex.key(m[3]), m[2], m.start(), m.end(), lex.key(m[4])
    if " cause" in raw or "導致" in raw or "导致" in raw:
        for m in _DIRECT_CAUSE.finditer(raw):
            yield "cause", lex.key(m[2] or m[4]), m[1] or m[3], m.start(), m.end(), ""


@dataclass(frozen=True, slots=True)
class Fact:
    kind: str
    key: str
    value: str
    document_id: str
    source_block_id: str
    page: int
    start_char: int
    end_char: int
    quote: str
    subject: str = ""
    test: bool = False
    condition: str = ""
    via: Fact | None = None

    def citation(self):
        return {
            "document_id": self.document_id,
            "source_block_id": self.source_block_id,
            "page": self.page,
            "start_char": self.start_char,
            "end_char": self.end_char,
            "quote": self.quote,
        }


def _matches(raw: str, lex):
    faq = _FAQ.fullmatch(raw)
    if faq:
        if faq[1].strip() and faq[2].strip():
            yield "faq", faq[1].strip(), faq[2].strip(), *faq.span(), ""
        return
    if _CAUTION.search(raw):
        return
    for rule in (_GLOSS, _AKA):
        for pair in rule.finditer(raw):
            left, right = pair[1] or pair[3], pair[2] or pair[4]
            if lex.key(left) != lex.key(right):
                yield "alias", lex.key(left), right, *pair.span(), ""
                yield "alias", lex.key(right), left, *pair.span(), ""
    yield from _relations(raw, lex)
    for marker in _ACRONYM.finditer(raw):
        short = marker[1]
        # Only accept a contiguous sequence whose initials spell the entire acronym.
        left = max(0, marker.start() - 160)
        words = list(_WORD.finditer(raw, left, marker.start()))[-len(short) :]
        if "".join(w[0][0].upper() for w in words) != short:
            continue
        start, end = words[0].start(), words[-1].end()
        if start and (raw[start - 1].isalnum() or raw[start - 1] == "-"):
            continue
        if raw[end : marker.start()].strip() or not re.fullmatch(
            r"[A-Za-z]+(?:[\s-]+[A-Za-z]+)*", raw[start:end]
        ):
            continue
        yield "expansion", short, raw[start:end], start, marker.end(), ""
        yield "short", lex.key(raw[start:end]), short, start, marker.end(), ""
    # Require a complete field, including the unit. Never accept a numeric prefix.
    if not any(s in raw for s in ("=", ":", "：")):
        return
    fields = [(0, raw)]
    for group in re.finditer(r"\([^()\r\n]{1,400}\)", raw):
        # Do not split decimal or thousands separators.
        offset = group.start() + 1
        for part in re.split(r",(?= )|[，;；]", group[0][1:-1]):
            fields.append((offset, part))
            offset += len(part) + 1
    for offset, field in fields:
        match = _FIELD.fullmatch(field.strip())
        if match and (len(match["label"]) >= 2 or match["value"][-1].isalpha()):
            start = offset + len(field) - len(field.lstrip())
            yield "number", lex.key(match["label"]), match["value"], start, start + len(match[0]), ""


def extract(document_id: str, block: BlockIR, lex=DEFAULT, *, prose=None):
    flags = block.metadata
    if (
        block.type not in (BlockType.TEXT, BlockType.PARAGRAPH)
        or not block.text
        or block.confidence not in (Confidence.HIGH, Confidence.MEDIUM)
        or flags.get("ocr")
        or flags.get("ocr_engine")
        or flags.get("origin") == "ocr"
        or flags.get("equation")
        or not block.id
        or block.page_number < 1
    ):
        return
    raw = block.text.raw_text
    if prose is not None:
        prose.add(document_id, block)
    for kind, key, value, start, end, condition in _matches(raw, lex):
        subject, test = material(raw, start) if kind == "number" else ("", False)
        if subject:
            # Include the actual material and test context in the cited span.
            start = 0 if test else raw.rfind("(", 0, start)
            if not test:
                start = max(0, start - 60)
        quote = raw[start:end]
        # Quotes are sliced directly from this one raw source. Do not bridge ambiguous columns.
        order = flags.get("reading_order")
        if "\n" in quote and isinstance(order, dict) and order.get("rule") == "fallback_row_major":
            continue
        if 0 <= start < end <= len(raw) and value in quote:
            yield Fact(
                kind,
                key,
                value,
                document_id,
                block.id,
                block.page_number,
                start,
                end,
                quote,
                subject,
                test,
                condition,
            )


def decide(facts, generation: str, query: Plan | None) -> dict:
    reason = "no_evidence" if query else "unsupported_question"
    values = {}
    for fact in facts:
        if fact.kind != "faq":
            if query is None or (fact.kind, fact.key) != (query.kind, query.key):
                continue
            if query.subject and fact.subject != query.subject:
                continue
            if query.test and not fact.test or query.condition != fact.condition:
                continue
        value = fact.value
        if fact.kind == "expansion":
            value = " ".join(value.split()).casefold()
        values.setdefault(value, fact)
    if len(values) != 1:
        return {
            "status": "unknown",
            "answer": "不知道",
            "reason": "conflict" if values else reason,
            "generation": generation,
            "citation": None,
        }
    fact = next(iter(values.values()))
    result = {
        "status": "answered",
        "answer": fact.value,
        "kind": fact.kind,
        "generation": generation,
        "citation": fact.citation(),
    }
    if fact.via:
        result["alias_citation"] = fact.via.citation()
        if fact.via.via:
            result["binding_citation"] = fact.via.via.citation()

    if query and query.op and fact.kind == "number":
        answer = calculate(fact.value, query.op, query.operand)
        if answer is None:
            return {**decide([], generation, query), "reason": "incompatible_unit"}
        result["answer"] = answer
        result["derivation"] = {"source": fact.value, "operator": query.op, "operand": query.operand}
    if fact.kind == "cause":
        chain = _CAUSE.fullmatch(fact.quote)
        result["derivation"] = {"effect": fact.key, "condition": fact.condition, "cause": fact.value}
        if chain:
            result["derivation"]["intermediate"] = chain[1]
    return result


def resolve(question, generation, lookup, query, lex=DEFAULT):
    """Apply identical scope and conflict rules to live extraction and indexed facts."""
    faq = lookup("faq", question.strip())
    if not query:
        return decide(faq, generation, None)

    if query.kind == "upstream":
        immediate = [f for f in lookup("cause", query.key) if not f.condition]
        if not immediate or len({f.value for f in immediate}) != 1:
            return (
                decide([], generation, query)
                if not immediate
                else {**decide([], generation, query), "reason": "conflict"}
            )
        bridge = lex.key(immediate[0].value)
        sources = [
            f
            for f in lookup("cause", bridge)
            if not f.condition and f.document_id in {m.document_id for m in immediate}
        ]
        if (
            not sources
            or bridge == query.key
            or any(lex.key(f.value) in (bridge, query.key) for f in sources)
        ):
            return decide([], generation, query)
        result = decide(sources, generation, Plan("cause", bridge))
        if result["status"] == "answered":
            end = next(m for m in immediate if m.document_id == result["citation"]["document_id"])
            result["second_citation"] = end.citation()
            result["derivation"] = {"cause": result["answer"], "intermediate": end.value, "effect": query.key}
        return result

    def field(key, request, authored=()):
        candidates = [*authored, *lookup("number", key)]
        definitions = lookup("alias", key)
        if len({lex.key(link.value) for link in definitions}) > 1:
            return {**decide([], generation, request), "reason": "conflict"}
        for link in definitions:
            for f in lookup("number", lex.key(link.value)):
                if f.document_id == link.document_id:
                    candidates.append(replace(f, key=key, via=link))
        # An explicit translation may lead to a variable or acronym. Keep the
        # full proof. Do not infer equivalence from proximity or cross documents.
        for link in [None, *definitions]:
            term = lex.key(link.value) if link else key
            bindings = [
                b
                for kind in ("symbol", "short")
                for b in lookup(kind, term)
                if link is None or b.document_id == link.document_id
            ]
            if len({b.value for b in bindings}) > 1:
                return {**decide([], generation, request), "reason": "conflict"}
            for binding in bindings:
                for f in lookup("number", lex.key(binding.value)):
                    if f.document_id == binding.document_id:
                        via = replace(link, via=binding) if link else binding
                        candidates.append(replace(f, key=key, via=via))
        return decide(candidates, generation, request)

    if query.op == "difference":
        if faq:
            return decide(faq, generation, None)
        operands = [field(key, Plan("number", key)) for key in (query.key, query.operand)]
        for result in operands:
            if result["status"] != "answered":
                return result
        a, b = operands
        if a["citation"]["document_id"] != b["citation"]["document_id"]:
            return {**decide([], generation, query), "reason": "different_documents"}
        value = calculate(a["answer"], query.op, b["answer"])
        if value is None:
            return {**decide([], generation, query), "reason": "incompatible_unit"}
        return {
            **a,
            "answer": value,
            "kind": "difference",
            "second_citation": b["citation"],
            **({"second_binding_citation": b["binding_citation"]} if "binding_citation" in b else {}),
            **({"second_alias_citation": b["alias_citation"]} if "alias_citation" in b else {}),
            "derivation": {"source": a["answer"], "operator": query.op, "operand": b["answer"]},
        }
    if query.kind == "number":
        return field(query.key, query, faq)
    return decide((*faq, *lookup(query.kind, query.key)), generation, query)


class FactIndex:
    """Build once, answer against an explicit document scope. Rebuild after any mutation."""

    def __init__(self, store: CollectionStore, *, aliases=(), live_probe=True):
        self.lex = Lexicon(aliases)
        self._prose = ProseIndex()
        self.store = store
        postings = {}
        self.block_count = 0
        with store.connection() as conn:
            conn.execute("BEGIN")
            self.generation = _identity_generation(conn, _header(conn))
            self.documents = frozenset(
                r[0] for r in conn.execute("SELECT document_id FROM packed_documents WHERE status='active'")
            )
            rows = conn.execute("""
                SELECT f.document_id, f.identity, f.payload FROM packed_documents d
                JOIN packed_fragments f USING (document_id,revision)
                WHERE d.status='active' AND f.kind='page_blocks'
            """)
            seen = set()
            for doc, identifier, data in rows:
                self.block_count += 1
                if not identifier:
                    continue
                if (doc, identifier) in seen:
                    raise ValueError("Ambiguous source block identity")
                seen.add((doc, identifier))
                payload = json.loads(data)
                if payload.get("id") != identifier:
                    raise ValueError("Source block identity mismatch")
                payload.pop("spans", None)
                for fact in extract(doc, block_from_plain_data(payload), self.lex, prose=self._prose):
                    postings.setdefault((doc, fact.kind, fact.key), []).append(fact)
            self._probe = RevisionProbe.capture(conn, store.path, self.generation) if live_probe else None
        self.postings = MappingProxyType({key: tuple(items) for key, items in postings.items()})
        # Index unqualified, unique facts once. Store no question strings or user responses.
        self._simple = {}
        self._direct = {}
        authored = {doc for doc, kind, _ in self.postings if kind == "faq"}
        for (doc, kind, key), facts in self.postings.items():
            if kind not in ("short", "expansion", "method", "number", "symbol"):
                continue
            if kind == "number" and any((doc, t, key) in self.postings for t in ("symbol", "short", "alias")):
                continue
            if all(f.value == facts[0].value for f in facts):
                self._simple[doc, kind, key] = facts[0]
                if doc not in authored:
                    for name in self.lex.alternatives(key):
                        self._direct[doc, kind, name] = facts[0]

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        """Release the optional Windows file handle. Future reads fall back to SQLite."""
        if self._probe is not None:
            self._probe.close()

    @property
    def revision_check(self):
        return "windows_rollback_probe" if self._probe and self._probe.unchanged() else "sqlite"

    def _resolve(self, question: str, document_ids: tuple[str, ...]) -> dict:
        if (
            not isinstance(document_ids, (list, tuple))
            or not document_ids
            or not all(isinstance(d, str) and d in self.documents for d in document_ids)
        ):
            return {"status": "error", "code": "invalid_scope", "answer": None}
        if not isinstance(question, str) or not question.strip() or len(question) > 240:
            return {"status": "error", "code": "invalid_question", "answer": None}

        if len(document_ids) == 1:
            match = _DIRECT.fullmatch(question)
            if match:
                column = match.lastindex
                kind = (
                    "",
                    "expansion",
                    "expansion",
                    "expansion",
                    "short",
                    "number",
                    "number",
                    "expansion",
                    "symbol",
                    "symbol",
                    "symbol",
                )[column]
                fact = self._direct.get((document_ids[0], kind, match[column]))
                if fact:
                    return {
                        "status": "answered",
                        "answer": fact.value,
                        "kind": kind,
                        "generation": self.generation,
                        "citation": fact.citation(),
                    }

        def lookup(kind, key):
            return [f for doc in document_ids for f in self.postings.get((doc, kind, key), ())]

        query = plan(question, self.lex)
        if query and len(document_ids) == 1 and not (query.op or query.subject or query.condition):
            doc = document_ids[0]
            fact = self._simple.get((doc, query.kind, query.key))
            if fact and (doc, "faq", question.strip()) not in self.postings:
                return {
                    "status": "answered",
                    "answer": fact.value,
                    "kind": fact.kind,
                    "generation": self.generation,
                    "citation": fact.citation(),
                }
        result = resolve(question, self.generation, lookup, query, self.lex)
        if result.get("reason") == "unsupported_question" or (
            result.get("reason") == "no_evidence"
            and query
            and query.kind == "number"
            and not query.op
            and question.lower().startswith(("what is ", "how long "))
        ):
            return self._prose.find(question, document_ids, self.generation) or result
        return result

    @contextmanager
    def snapshot(self):
        """Pin a short read transaction. Callers must not wait on a model or user inside it."""
        active = True
        with self.store.connection(reuse=True) as conn:
            conn.execute("BEGIN")
            fresh = _identity_generation(conn, _header(conn)) == self.generation

            def lookup(question, scope):
                if not active:
                    raise RuntimeError("Snapshot closed")
                if not fresh:
                    return {"status": "error", "code": "stale_index", "answer": None}
                return self._resolve(question, scope)

            try:
                yield lookup
            finally:
                active = False

    def ask_batch(self, requests: list[tuple[str, tuple[str, ...]]]) -> list[dict]:
        with self.snapshot() as lookup:
            return [lookup(question, scope) for question, scope in requests]

    def ask(self, question: str, document_ids: tuple[str, ...]) -> dict:
        if self._probe is not None and self._probe.unchanged():
            return self._resolve(question, document_ids)
        with self.snapshot() as lookup:
            return lookup(question, document_ids)
