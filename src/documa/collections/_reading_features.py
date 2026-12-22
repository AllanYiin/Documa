"""Lexical postings, shallow phrases and interpretable evidence tests for English prose.

No word IDs, document IDs, raw strings, or embeddings are passed to the ranker.
Offsets always refer to the original Unicode source.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from collections import Counter, defaultdict
from functools import lru_cache

_WORD = re.compile(r"\d+(?:[,.]\d+)*%?|[^\W\d_]+(?:[-’'][^\W\d_]+)*|[^\s]", re.UNICODE)
_BREAK = re.compile(r'(?<=[.!?])\s+(?=[A-Z0-9"“])|[\r\n]+')
_PUNCT = re.compile(r"^[^\w]+$")
_DATE = set("january february march april may june july august september october november december".split())
_NUMBER = set(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty hundred thousand million billion trillion first second third fourth fifth sixth seventh eighth ninth tenth".split()
)
_PRONOUN = set("he she his her their they them it its these this those such".split())
_NEGATE = set("not no without never neither nor except excluding failed lack unlike".split())
_AUX = set(
    "am is was are be being been were has had have did do does can could may would should will".split()
)
_PREP = set(
    "from for as through between since during after before at by in on of to into about with over near under until against than within".split()
)
_ART = {"a", "an", "the"}
_COORD = set("or and but while although however also then".split())
_WH = set("what when where who whom whose how which why".split())
_FUNCTION = (
    _AUX
    | _PREP
    | _ART
    | _COORD
    | _WH
    | _PRONOUN
    | {"there", "that", "some", "many", "much", "other", "most", "more", "very"}
)
_REL = [
    "of",
    "in",
    "on",
    "by",
    "with",
    "to",
    "from",
    "for",
    "as",
    "at",
    "during",
    "after",
    "before",
    "since",
    "until",
    "than",
    "between",
    "under",
]
_IRREGULAR = dict(
    zip(
        "made written wrote gave given won held born taught led took taken sold built bought began known grew became died was were is are been".split(),
        "make write write give give win hold birth teach lead take take sell build buy begin know grow become die be be be be be".split(),
        strict=True,
    )
)
_QTYPES = ("who", "when", "where", "how many", "how much", "why", "how", "which", "what", "whose", "whom")
_QHEAD = {
    **dict.fromkeys("name person people individual man woman".split(), 1),
    **dict.fromkeys("year date time century decade month day period".split(), 2),
    **dict.fromkeys("country city town region area place continent state location".split(), 3),
    **dict.fromkeys("number amount total percentage percent population age".split(), 4),
    **dict.fromkeys("organization company group party team".split(), 5),
    **dict.fromkeys("type sort kind form".split(), 6),
    **dict.fromkeys("cause reason purpose".split(), 7),
}


# Fixed linguistic classes shared across all documents.
def category(token):
    s = token.casefold()
    if s in _DATE:
        return 1
    if s.isdecimal() and len(s) == 4 and 1000 <= int(s) <= 2200:
        return 2
    if s[0].isdigit() or s in _NUMBER:
        return 3
    if s in _ART:
        return 4
    if s in _AUX:
        return 5
    if s in _PREP:
        return 6
    if s in _PRONOUN:
        return 7
    if s in _COORD:
        return 8
    if s in _NEGATE:
        return 9
    if s in _WH:
        return 10
    if token.isupper():
        return 11
    if token[0].isupper():
        return 12
    if s in _IRREGULAR or (len(s) > 4 and s.endswith(("ed", "ing", "ize", "ise"))):
        return 13
    if s.endswith(("tion", "ness", "ment", "ism", "ity")):
        return 14
    if s.endswith(("ic", "al", "ive", "ous", "able", "ary")):
        return 15
    if s.endswith("ly"):
        return 16
    if s.endswith("s"):
        return 17
    return 18


@lru_cache(maxsize=65536)
def root(word):
    s = word.replace("’", "'").removesuffix("'s")
    if s in _IRREGULAR:
        lemma = _IRREGULAR[s]
        return lemma.removesuffix("e") if len(lemma) > 3 else lemma
    if len(s) < 4 or s in _FUNCTION:
        return s
    if s.endswith(("ies", "ied")):
        s = s[:-3] + "y"
    elif s.endswith("s") and not s.endswith(("ss", "is", "us")):
        s = s[:-1]
    if len(s) > 4:
        for end in ("ing", "ed", "ion", "ly", "er"):
            if s.endswith(end) and len(s) - len(end) >= 3:
                s = s[: -len(end)]
                if len(s) > 3 and s[-1] == s[-2] and s[-1] not in "sl":
                    s = s[:-1]
                break
    return s.removesuffix("e") if len(s) > 3 else s


def tokens(text):
    return [m for m in _WORD.finditer(text) if not _PUNCT.match(m[0])]


def relation(s):
    return _REL.index(s) + 1 if s in _REL else 0


@dataclass(slots=True)
class Question:
    terms: frozenset
    surface: frozenset
    proper: frozenset
    pairs: frozenset
    numbers: frozenset
    kind: int
    head: int
    focus: str
    neg: bool
    passive: bool
    prep: int
    first: str
    last: str
    modifiers: frozenset
    order: tuple
    alternatives: frozenset
    verbs: frozenset


def analyze(text, links=None):
    words = [m[0] for m in tokens(text)]
    lower = [w.casefold() for w in words]
    roots = [root(s) for s in lower]
    terms = [r for r, w in zip(roots, lower) if w not in _FUNCTION]
    if not terms:
        return None
    offset = next((i for i, t in enumerate(lower) if t in _WH), 0)
    opening = " ".join(lower[offset : offset + 2])
    key = opening if opening in _QTYPES else lower[offset]
    kind = _QTYPES.index(key) + 1 if key in _QTYPES else 0
    head = next((_QHEAD[w] for w in lower[offset + 1 : offset + 4] if w in _QHEAD), 0)
    return Question(
        frozenset(terms),
        frozenset(lower),
        frozenset(r for w, r in zip(words, roots) if w[0].isupper() and w.casefold() not in _FUNCTION),
        frozenset(zip(roots, roots[1:])),
        frozenset(r for w, r in zip(words, roots) if w[0].isdigit()),
        kind,
        head,
        terms[0],
        bool(_NEGATE.intersection(lower)),
        "by" in lower or any(t in {"is", "was", "were", "are"} for t in lower),
        next((relation(t) for t in lower if relation(t)), 0),
        terms[0],
        terms[-1],
        frozenset(
            set(lower)
            & {
                "before",
                "after",
                "first",
                "last",
                "largest",
                "smallest",
                "only",
                "most",
                "least",
                "earliest",
                "latest",
            }
        ),
        tuple(terms),
        frozenset(alias for term in terms for alias in (links or {}).get(term, ())),
        frozenset(r for w, r in zip(words, roots) if category(w) == 13),
    )


class Sentence:
    __slots__ = (
        "source",
        "start",
        "text",
        "words",
        "forms",
        "roots",
        "classes",
        "names",
        "content",
        "pairs",
        "boundary",
        "previous",
        "position",
        "spans",
        "prefix",
        "ends",
        "neg",
        "counts",
        "surface",
    )

    def __init__(self, source, start, text, parts, position, previous):
        self.source, self.start, self.text, self.position = source, start, text, position
        self.words = [m[0] for m in parts]
        self.prefix = [m.start() for m in parts]
        self.ends = [m.end() for m in parts]
        self.forms = [w.casefold() for w in self.words]
        self.surface = frozenset(self.forms)
        self.classes = [category(w) for w in self.words]
        self.roots = [root(w) for w in self.forms]
        self.counts = Counter(self.roots)
        self.names = {r for r, t in zip(self.roots, self.classes) if t in (11, 12)}
        self.content = {r for r, w in zip(self.roots, self.forms) if w not in _FUNCTION}
        self.pairs = set(zip(self.roots, self.roots[1:]))
        self.neg = bool(_NEGATE.intersection(self.forms))
        self.previous = previous if _PRONOUN.intersection(self.forms[:4]) else None
        self.boundary = (
            [True] + [not text[a:b].isspace() for a, b in zip(self.ends, self.prefix[1:])] + [True]
        )
        self.spans = tuple(self._spans())

    def _spans(self):
        """Candidate endpoints are word boundaries, with multiword names, quantities and noun groups."""
        n = len(self.words)
        for a in range(n):
            if self.forms[a] in _FUNCTION and self.classes[a] not in (1, 3, 4):
                continue
            for b in range(a, min(n, a + 12)):
                if b > a and (self.boundary[b] or self.classes[b] in (5, 10, 9)):
                    gap = self.text[self.ends[b - 1] : self.prefix[b]]
                    if gap not in (", ", ". ", "-", "–", "/") or self.classes[b] not in (1, 2, 3, 11, 12):
                        break
                if self.forms[b] in _FUNCTION:
                    continue
                if (
                    b - a >= 4
                    and self.classes[b] not in (1, 2, 3, 11, 12)
                    and b + 1 < n
                    and not self.boundary[b + 1]
                    and self.classes[b + 1] not in (5, 6, 8, 10, 13)
                ):
                    continue
                if (
                    b - a >= 5
                    and self.classes[a] not in (1, 2, 3, 11, 12)
                    and not self.boundary[a]
                    and self.classes[a - 1] not in (4, 5, 6)
                ):
                    continue
                yield a, b

    def span(self, a, b):
        return self.text[self.prefix[a] : self.ends[b]]


def sentences(source, text):
    start = 0
    previous = None
    position = 0
    for end in [m.start() for m in _BREAK.finditer(text)] + [len(text)]:
        line = text[start:end]
        offset = start + len(line) - len(line.lstrip())
        start = end
        line = line.strip()
        if not line or len(line) > 3200 or line.endswith("?"):
            continue
        parts = tokens(line)
        if len(parts) < 2 or len(parts) > 200:
            continue
        s = Sentence(source, offset, line, parts, position, previous)
        previous = s
        position += 1
        yield s


class Passage:
    """Sentence postings are identifiers, never semantic embeddings."""

    def __init__(self):
        self.postings = defaultdict(list)
        self.lines = []

    def add(self, source, text):
        for s in sentences(source, text):
            self.lines.append(s)
            for term in s.content:
                self.postings[term].append(s)

    def select(self, q):
        count = Counter()
        for term in sorted(q.terms):
            count.update(self.postings.get(term, ()))
        for term in sorted(q.alternatives - q.terms):
            for s in self.postings.get(term, ()):
                count[s] += 0.42
        if not count:
            return []
        ranked = []
        for s, n in count.items():
            total = n + 0.65 * len(q.pairs & s.pairs) + 0.32 * len(q.proper & s.names)
            if s.previous:
                total += 0.32 * len((q.terms - s.content) & s.previous.content)
            ranked.append((total, s))
        return sorted(ranked, key=lambda x: (-x[0], x[1].start))[:3]


def examples(q, ranked, frequency=None):
    """Each numeric column is a count, a position, or a grammatical test."""
    for rank, (score, s) in enumerate(ranked):
        n = len(s.roots)
        hits = [int(t in q.terms) for t in s.roots]
        overlap = len(q.terms & s.content)
        cover = overlap / len(q.terms)
        shared = len(q.pairs & s.pairs)
        prior = s.previous.content if s.previous else set()
        missing = q.terms - s.content
        freqs = frequency or {}
        ordered = [w for w in s.roots if w in q.terms]
        ordered_pairs = set(zip(ordered, ordered[1:]))
        paired = sum((a, b) in ordered_pairs for a, b in zip(q.order, q.order[1:]))
        relevant = q.terms & s.content
        # Question role agreement, distance to named anchors and predicate modifiers.
        common = [
            len(q.verbs & s.content),
            len(q.proper - s.content - prior),
            int(q.first in relevant and q.last in relevant),
            int(q.neg and not s.neg),
            len(q.modifiers - s.surface),
            min((i for i, t in enumerate(hits) if t), default=n) / n,
            len(q.terms - s.content) - len(q.alternatives & s.content),
            len(missing),
            len(q.verbs - s.content),
            len(q.verbs),
            len((q.alternatives - q.terms) & s.content),
            min((freqs.get(w, 0) for w in missing), default=300),
            sum(freqs.get(w, 0) < 10 for w in missing),
            len(q.terms & prior),
            paired,
            paired / max(1, len(q.order) - 1),
            len(q.surface - s.surface),
            len(q.surface),
            len(s.surface),
            len(q.proper & s.names),
            sum(
                w in s.surface
                for w in ("earlier", "later", "only", "least", "never", "first", "last", "most", "more")
            ),
            len(q.surface.intersection(_PREP) - s.surface),
            sum(s.counts[w] > 1 for w in q.terms),
            q.kind,
            q.head,
            len(q.terms),
            len(q.proper),
            int(q.neg),
            int(q.passive),
            q.prep,
            rank,
            n,
            min(s.position, 5),
            int(s.neg),
            int(s.neg != q.neg),
            overlap,
            cover,
            shared,
            shared / max(1, len(q.pairs)),
            len(q.proper - s.content),
            len(q.numbers - s.content),
            len(q.terms - s.content - prior),
            int(bool(prior)),
            len(q.modifiers - s.surface),
            score,
            ranked[0][0] - score,
            score - (ranked[rank + 1][0] if rank + 1 < len(ranked) else 0),
            int(q.focus in s.content),
            int(q.last in s.content),
            len(q.surface & s.surface),
        ]
        t = s.classes
        r = s.roots
        f = s.forms
        left = [-100]
        for i in range(n):
            left.append(i if hits[i] else left[-1])
        right = [n + 100] * (n + 1)
        for i in range(n - 1, -1, -1):
            right[i] = i if hits[i] else right[i + 1]
        # Prefix counts keep the cost independent of the candidate length.
        sums = [[0] for _ in range(5)]
        for i in range(n):
            for seq, flag in zip(
                sums, (hits[i], t[i] in (11, 12), t[i] in (1, 2, 3), t[i] in (5, 13), f[i] in q.surface)
            ):
                seq.append(seq[-1] + flag)
        local = [freqs.get(term, 0) for term in r]
        near = [q.order.index(term) + 1 if term in q.terms else 0 for term in r]
        for a, b in s.spans:
            z = b + 1
            if a == b and (hits[a] or t[a] == 4):
                continue
            if hits[a] or hits[b]:
                if b - a > 5 and t[a] not in (11, 12):
                    continue
            prev = t[a - 1] if a else 0
            nxt = t[z] if z < n else 0
            dl = a - left[a]
            dr = right[z] - b
            prevword = f[a - 1] if a else ""
            nextword = f[z] if z < n else ""
            length = z - a
            proper = sums[1][z] - sums[1][a]
            numeric = sums[2][z] - sums[2][a]
            yield (
                s,
                a,
                b,
                common
                + [
                    int(r[a] in q.proper),
                    int(r[b] in q.proper),
                    int(a > 0 and r[a - 1] in q.proper),
                    int(z < n and r[z] in q.proper),
                    int(a == 0 and q.first in r[z : z + 3]),
                    int(b == n - 1 and q.last in r[max(0, a - 3) : a]),
                    int(prevword in _PREP and relation(prevword) == q.prep),
                    int(t[a] == 1 and numeric == length),
                    int(prevword in ("because", "since", "through", "by", "using", "due", "as", "so", "for")),
                    int(nextword in ("because", "which", "who", "when", "where", "that", "whose")),
                    int(
                        t[a] in (1, 2, 3)
                        and nextword in ("million", "billion", "thousand", "century", "percent")
                    ),
                    int(q.first in r[z : z + 2]),
                    int(q.first in r[max(0, a - 2) : a]),
                    near[a],
                    near[b],
                    near[a - 1] if a else 0,
                    near[z] if z < n else 0,
                    near[left[a]] if dl < 100 else 0,
                    near[right[z]] if dr < 100 else 0,
                    local[a],
                    local[b],
                    local[a - 1] if a else -1,
                    local[z] if z < n else -1,
                    int(r[a] in q.alternatives),
                    int(r[b] in q.alternatives),
                    int(s.words[a].endswith("'s")),
                    int(s.words[b].endswith("'s")),
                    int(prevword in _AUX),
                    int(nextword in _AUX),
                    int(a > 0 and r[a - 1] in q.verbs),
                    int(z < n and r[z] in q.verbs),
                    int(a > 1 and r[a - 2] in q.terms),
                    int(z + 1 < n and r[z + 1] in q.terms),
                    int(a > 0 and a > 1 and (r[a - 2], r[a - 1]) in q.pairs),
                    int(z + 1 < n and (r[z], r[z + 1]) in q.pairs),
                    int(dl <= 2 and dr <= 2),
                    int(prevword == "by" and q.kind == 1),
                    int(prevword == "in" and q.kind == 2),
                    int(t[a] == 4),
                    int(nxt == 13 and length > 1),
                    int(dl == 1 and prev == 13),
                    int(dr == 1 and nxt == 13),
                    length,
                    a / n,
                    (n - z) / n,
                    t[a],
                    t[b],
                    prev,
                    nxt,
                    t[a - 2] if a > 1 else 0,
                    t[z + 1] if z + 1 < n else 0,
                    relation(prevword),
                    relation(nextword),
                    int(s.boundary[a]),
                    int(s.boundary[z]),
                    int(prevword in q.surface),
                    int(nextword in q.surface),
                    int(a > 0 and r[a - 1] == q.focus),
                    int(z < n and r[z] == q.focus),
                    int(a > 0 and r[a - 1] == q.last),
                    int(z < n and r[z] == q.last),
                    min(dl, 15),
                    min(dr, 15),
                    min(dl, dr),
                    int(dl + dr == 2),
                    sums[0][z] - sums[0][a],
                    proper,
                    proper / length,
                    numeric,
                    numeric / length,
                    sums[3][z] - sums[3][a],
                    sums[4][z] - sums[4][a],
                    int(t[a] == 2 or t[b] == 2),
                    len(s.words[a]),
                    len(s.words[b]),
                    s.counts[r[a]],
                    s.counts[r[b]],
                    int(prev in (11, 12) and t[a] in (11, 12)),
                    int(nxt in (11, 12) and t[b] in (11, 12)),
                    int(s.words[b].endswith("%")),
                    int(s.words[a].isupper()),
                    int(s.words[b].isupper()),
                    int(a > 0 and s.text[s.prefix[a] - 1] in "\"“'("),
                    int(s.text[s.ends[b] : s.ends[b] + 1] in ("”", '"', ")", ",")),
                    sum(hits[max(0, a - 4) : a]),
                    sum(hits[z : z + 4]),
                    int(q.kind in (1, 11) and proper == length),
                    int(q.kind in (2, 4, 5) and numeric > 0),
                    int(q.kind == 3 and prevword in ("in", "at", "from", "near")),
                ],
            )
