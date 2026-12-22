"""Synthetic counterexamples for question-grouped ranking, independent of blind data."""

from concurrent.futures import ThreadPoolExecutor

import pytest

from benchmarks.answer_index.blind import pack
from documa.collections import CollectionStore, CompetitionIndex, IntervalIndex
from documa.collections._interval_terms import query, tokenize

native = pytest.importorskip("documa.collections._intervals")
DATE = "When was the museum established?"


@pytest.fixture
def store(tmp_path):
    path = pack(
        tmp_path,
        {
            "a": [
                "🎨 The museum was established in 1967 in Nebraska.",
                "額定電壓：3.3 V",
            ],
            "b": ["The museum was established in 2005 in Maine."],
            "negative": ["The museum was not established in 1967."],
            "conditional": ["If approved, the museum would be established in 1967."],
            "unrelated": ["The archive was established in 1987."],
            "ambiguous": [
                "The museum was established in 1967. The museum was established in 1988."
            ],
            "competing": [
                "The library opened in 1967. The museum was established in 1981."
            ],
            "repeated": [
                "The museum was established in 1967. The museum was established in 1967."
            ],
        },
    )
    with CollectionStore.open(path, read_only=False) as packed:
        yield packed


def test_identical_pools_and_raw_provenance(store):
    with IntervalIndex(store) as baseline, CompetitionIndex(store) as index:
        for doc in index.documents:
            for question in (
                DATE,
                "Where was the museum established?",
                "Who built the collection?",
            ):
                old, new = [
                    r.candidates(question, doc)["locations"] for r in (baseline, index)
                ]
                assert sorted(old) == sorted(new)
        result = index.ask(DATE, ("a",))
        assert result["kind"] == "competition" and result["answer"] == "1967"
        c = result["citation"]
        raw = store.export_ir("a")["pages"][0]["blocks"][0]["text"]["raw_text"]
        assert raw[c["answer_start"] : c["answer_end"]] == result["answer"]
        assert raw[c["start_char"] : c["end_char"]] == c["quote"]
        assert index.ask(DATE, ("competing",))["answer"] == "1981"
        assert index.ask(DATE, ("repeated",))["answer"] == "1967"


def test_contradictions_and_scope(store):
    with CompetitionIndex(store) as index:
        for doc in ("conditional", "negative", "unrelated", "ambiguous"):
            result = index.ask(DATE, (doc,))
            assert result["status"] == "unknown" and result["citation"] is None, doc
        assert index.ask(DATE, ("a", "b"))["reason"] == "conflict"
        assert index.ask(DATE, ("bad",))["code"] == "invalid_scope"
        assert index.ask(" ", ("a",))["code"] == "invalid_question"
        assert index.ask("額定電壓是多少？", ("a",))["answer"] == "3.3 V"


def test_generation_batch_and_concurrent_calls(store):
    with CompetitionIndex(store) as index:
        request = DATE, ("b",)
        first = index.ask(*request)
        assert first["answer"] == "2005"
        with ThreadPoolExecutor(max_workers=4) as workers:
            assert (
                list(workers.map(lambda _: index.ask(*request), range(16)))
                == [first] * 16
            )
        assert index.ask_batch([request]) == [first]
        store.delete_document("b")
        assert index.ask(*request)["code"] == "stale_index"
        assert index.candidates(DATE, "b")["code"] == "stale_index"


def test_rank_budget_and_early_exit(store):
    with CompetitionIndex(store) as index:
        engine = index._prose.engine
        for n in (1, 8, 30):
            passage = native.Passage(
                [
                    [*tokenize(f"The museum was established in {1900 + i}.")[0]]
                    for i in range(n)
                ]
            )
            terms = query(DATE)
            _, _, size, locations = engine.infer(passage, terms, True)
            width, payload = engine.training(passage, terms, False)
            assert len(payload) == 4 * (width + 2) * min(16, max(1, size // 4))
            assert len(locations) == size
            assert engine.infer(passage, terms, False)[3] == []
        assert engine.infer(native.Passage([]), query(DATE), False)[0] is None
    with pytest.raises(ValueError):
        native.Competition("{}", "{}")


def test_blind_scorer_rejects_misaligned_answer_and_disputed_negatives():
    from benchmarks.answer_index.evaluate_competition import annotations, assess

    text = "Blue next to Blue"
    answer = {
        "status": "answered",
        "answer": "Blue",
        "citation": {
            "document_id": "a",
            "page": 1,
            "source_block_id": "b0",
            "start_char": 0,
            "end_char": len(text),
            "quote": text,
            "answer_start": 0,
            "answer_end": 4,
        },
    }
    gold = [{"text": "Blue", "answer_start": 13}]
    assert assess(answer, "a", [text], gold) == "wrong"
    answer["citation"].update(answer_start=13, answer_end=17)
    assert assess(answer, "a", [text], gold) == "correct_answer"
    negative = {"answer": {"unanswerable": True, "extractive_spans": []}}
    positive = {"answer": {"unanswerable": False, "extractive_spans": ["Blue"]}}
    assert annotations("QASPER", text, {"answers": [negative, positive]}) is None
    assert annotations("QASPER", text, {"answers": [negative]}) == []
    assert len(annotations("QASPER", text, {"answers": [positive]})) == 2
