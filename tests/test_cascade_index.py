"""Fabricated regression paragraphs, no held-out examples."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from documa.collections._reading_features import Passage, analyze, examples
from documa.collections.cascade_index import (
    CascadeIndex,
    ContrastReader,
    Shortlist,
    _STATIC,
    _DYNAMIC,
    _contradiction,
    _project,
    _screen,
)
from documa.collections.collection_store import CollectionStore

SAMPLE = (
    "The museum was established in 1967 in Nebraska. "
    "The museum was named after its first director, Alfred Dewey. "
    "The collection includes 435 original sculptures and 340 paintings."
)


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from benchmarks.answer_index.blind import pack

    filename = pack(tmp_path, {"a": [SAMPLE, "額定電壓：3.3 V"], "b": [SAMPLE.replace("1967", "1993")]})
    with CollectionStore.open(filename, read_only=False) as value:
        yield value


def test_projection_matches_original_and_does_not_mutate_shared_spans():
    r = ContrastReader()
    p = Passage()
    p.add(("a", "b", 1), SAMPLE)
    short = Shortlist(p, r.frequency, _screen(True))
    originals = [s.spans for s in p.lines]
    for question in (
        "Who named the museum?",
        "Where was the museum established?",
        "How many original sculptures are in the collection?",
        "What did Alfred Dewey do?",
    ):
        q = analyze(question, r.links)
        ranked = p.select(q)
        original = list(examples(q, ranked, r.frequency))
        actual = list(_project(q, ranked, short.static))
        assert actual
        for (s, a, b, row), (i, c, d, small) in zip(original, actual, strict=True):
            assert (s, a, b) == (ranked[i][1], c, d)
            assert small == tuple(row[x] for x in _STATIC + _DYNAMIC)
        selected = list(examples(q, short.select(q), r.frequency))
        assert len(selected) == min(24, len(actual))
        assert originals == [s.spans for s in p.lines]


@pytest.mark.parametrize(
    "question,quote,value,reason",
    [
        ("Who founded Delta?", "Mira did not found Delta.", "Mira", "polarity_mismatch"),
        (
            "Where was the archive established?",
            "The archive might have been established in Rome.",
            "Rome",
            "hypothetical",
        ),
        ("Where did Delta open in 1984?", "Delta opened in Paris in 2007.", "Paris", "missing_qualifier"),
        ("Where did Mira work?", "Mira worked in Oslo, while Alex worked in Paris.", "Paris", "wrong_clause"),
        ("Where did Mira work?", "Mira worked in Oslo, while Alex worked in Paris.", "Oslo", None),
    ],
)
def test_local_constraints(question, quote, value, reason):
    a = quote.index(value)
    item = {
        "citation": {
            "quote": quote,
            "start_char": 31,
            "answer_start": 31 + a,
            "answer_end": 31 + a + len(value),
        }
    }
    assert _contradiction(analyze(question), question, item) == reason


def test_independent_answers_are_cited_scoped_and_current(store):
    with CascadeIndex(store) as fast, CascadeIndex(store, native=False, live_probe=False) as portable:
        ask = ("When was the museum established?", ("a",))
        result = fast.ask(*ask)
        assert result["answer"] == "1967"
        c = result["citation"]
        assert SAMPLE[c["answer_start"] : c["answer_end"]] == "1967"
        assert result == portable.ask(*ask)
        assert fast.ask(ask[0], ("b",))["answer"] == "1993"
        assert fast.ask(ask[0], ("a", "b"))["reason"] == "conflict"
        assert fast.ask("Who designed the museum?", ("a",))["answer"] == "不知道"
        assert fast.ask("額定電壓是多少？", ("a",))["answer"] == "3.3 V"
        assert fast.ask(ask[0], ())["code"] == "invalid_scope"
        questions = [ask, ("Where was the museum established?", ("a",))] * 12
        with ThreadPoolExecutor(max_workers=4) as pool:
            replies = list(pool.map(lambda args: fast.ask(*args), questions))
        assert replies == portable.ask_batch(questions)
        store.delete_document("a")
        assert fast.ask(*ask)["code"] == "stale_index"
        assert portable.ask(*ask)["code"] == "stale_index"


def test_quac_majority_and_scope(store):
    from benchmarks.answer_index.evaluate_cascade import labels

    no = {"text": "CANNOTANSWER", "answer_start": -1}
    yes = {"text": "sample", "answer_start": 0}
    assert labels("quac", {"answers": [yes, no]}, "sample") == []
    assert labels("quac", {"answers": [yes, no, yes]}, "sample") == [yes, yes]
