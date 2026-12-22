"""Synthetic evidence checks independent of development and blind corpora."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from documa.collections._interval_terms import query, tokenize
from documa.collections.collection_store import CollectionStore
from documa.collections.interval_index import IntervalIndex, _consistent

native = pytest.importorskip("documa.collections._intervals")

SENTENCE = "The coastal archive preserves detailed calendars of regional trade, local customs and public festivals for visitors from distant islands"
DEMO = (
    "The museum was established in 1967 in Nebraska. "
    "The museum was named after its first director, Alfred Dewey. "
    "The collection includes 435 original sculptures and 340 paintings."
)


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from benchmarks.answer_index.blind import pack

    path = pack(
        tmp_path,
        {"a": [DEMO, "額定電壓：3.3 V", "🎉 " + SENTENCE + "."], "b": [DEMO.replace("1967", "1988")]},
    )
    with CollectionStore.open(path, read_only=False) as s:
        yield s


def test_bounds_and_unlimited_phrase_structure(store):
    with IntervalIndex(store) as index:
        q = "What does the coastal archive preserve?"
        hits = index.candidates(q, "a")
        assert hits["status"] == "ok"
        assert ("b2", 2, 2 + len(SENTENCE)) in hits["locations"]
        assert len(SENTENCE.split()) > 12
        for key, start, end in hits["locations"]:
            text = [DEMO, "額定電壓：3.3 V", "🎉 " + SENTENCE + "."][int(key[1:])]
            assert 0 <= start < end <= len(text)
        assert index.candidates(q, "nonexistent")["code"] == "invalid_scope"
        assert index.candidates("", "a")["code"] == "invalid_question"


def test_event_recall_beyond_three_and_adaptive_pool():
    from documa.collections.interval_index import _engine

    engine = _engine()
    q = query("When was the community archive established?")
    assert q is not None

    def inspect(total):
        doc = native.Passage(
            [tokenize(f"The community archive was established in {1920 + i}.")[0] for i in range(total)]
        )
        top, margin, count, spans = engine.infer(doc, q, True)
        assert count == len(spans) and top == spans[0]
        assert len({s[0] for s in spans}) == total
        assert engine.infer(doc, q, False) == (top, margin, count, [])
        return count

    assert inspect(8) > inspect(1)
    assert inspect(8) > 24


def test_exact_facts_rejection_and_revisions(store):
    with IntervalIndex(store) as index:
        ask = ("When was the museum established?", ("a",))
        result = index.ask(*ask)
        assert result["answer"] == "1967"
        cite = result["citation"]
        assert DEMO[cite["answer_start"] : cite["answer_end"]] == "1967"
        assert index.ask(ask[0], ("a", "b"))["reason"] == "conflict"
        assert index.ask("Who designed the museum?", ("a",))["status"] == "unknown"
        assert index.ask("額定電壓是多少？", ("a",))["answer"] == "3.3 V"
        assert index.ask("額定功率是多少？", ("a",))["answer"] == "不知道"
        assert index.ask(*ask) == index.ask_batch([ask])[0]
        store.delete_document("a")
        assert index.ask(*ask)["code"] == "stale_index"
        assert index.candidates(ask[0], "a")["code"] == "stale_index"


def test_deterministic_parallel_reader(store):
    with IntervalIndex(store) as index:
        with ThreadPoolExecutor(max_workers=4) as pool:
            answers = list(
                pool.map(lambda _: index.ask("Where was the museum established?", ("a",)), range(32))
            )
        assert {r["answer"] for r in answers} == {"Nebraska"}


def test_guards_reject_unrelated_or_wrong_answer_types():
    c = {"quote": "The library was built in 1930 in Denver."}
    assert not _consistent(query("Where was the library built?"), "1930", c)
    assert not _consistent(query("What was built in 1920?"), "library", c)
    assert not _consistent(query("What was not built in Denver?"), "library", c)
    assert not _consistent(query("Who visited Oslo?"), "library", c)
    assert _consistent(query("Where was the library built?"), "Denver", c)


def test_invalid_trees_are_not_executed():
    for raw in ('{"start":[[[0,1,0,0]]]}', '{"gate":[[[9999,0,1,1],0]]}', "not-json"):
        with pytest.raises(ValueError):
            native.Engine(raw)
