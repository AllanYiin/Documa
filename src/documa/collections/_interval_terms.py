"""Document-side lexical metadata and question-side constraints for the native span reader."""

from __future__ import annotations

from functools import lru_cache
from importlib.resources import files
import re
import json

from ._reading_features import analyze, category, relation, root, tokens, _NEGATE, _FUNCTION, _AUX

_SENTENCE = re.compile(r"[.!?。！？\r\n]")
_CLAUSE = re.compile(r"[;:；—]")
_ABBREVIATION = {"mr", "ms", "mrs", "dr", "prof", "st", "jr", "sr", "vs", "etc", "e.g", "i.e"}
_CONNECT = {"but", "although", "however", "whereas", "while", "because", "since", "unless", "instead"}


@lru_cache(maxsize=1)
def vocabulary():
    data = json.loads(files("documa.collections").joinpath("reading_profile.json").read_bytes())
    return data["frequency"], data["links"]


def tokenize(text):
    frequency, _ = vocabulary()
    data = []
    offsets = []
    last = 0
    previous = ""
    for m in tokens(text):
        word = m[0]
        form = word.casefold()
        stem = root(form)
        gap = text[last : m.start()]
        boundary = 0
        if not data or (
            _SENTENCE.search(gap)
            and not (
                gap.startswith(".")
                and (previous in _ABBREVIATION or len(previous) == 1 and previous.isalpha())
            )
        ):
            boundary = 3
        elif _CLAUSE.search(gap) or form in _CONNECT:
            boundary = 2
        elif gap.strip():
            boundary = 1
        flags = int(form in _NEGATE or form.endswith(("n't", "n’t"))) + 2 * int(form not in _FUNCTION)
        data.append((form, stem, category(word), relation(form), frequency.get(stem, 0), flags, boundary))
        offsets.append((m.start(), m.end()))
        previous = form
        last = m.end()
    return data, offsets


def query(text):
    _, links = vocabulary()
    q = analyze(text, links)
    if not q:
        return None
    kind = q.kind
    if not kind:
        first = next(iter(tokens(text)), None)
        if first and first[0].casefold() in _AUX:
            kind = 12
        else:
            kind = 13
    return (
        q.order,
        set(q.surface),
        set(q.alternatives),
        set(q.proper),
        set(q.verbs),
        kind,
        q.head,
        q.neg,
        q.prep,
    )
