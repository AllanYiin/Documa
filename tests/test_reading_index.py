"""Regression checks on fabricated material only. The sealed questions stay outside CI."""

import json
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from documa.collections.collection_store import CollectionStore
from documa.collections.reading_index import EvidenceReader, ReadingIndex, profile
from documa.collections._reading_features import Passage, analyze, examples

TEXT = (
    "The museum was established in 1967 in Nebraska. "
    "The museum was named after its first director, Alfred Dewey. "
    "The collection includes 435 original sculptures and 340 paintings."
)


@pytest.fixture
def packed(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from benchmarks.answer_index.blind import pack

    path = pack(tmp_path, {"one": [TEXT, "額定電壓：3.3 V"], "two": [TEXT.replace("1967", "1932")]})
    with CollectionStore.open(path, read_only=False) as store:
        yield store


def test_slot_extraction_keeps_source_boundaries(packed):
    with ReadingIndex(packed) as index:
        for question, expected in (
            ("When was the museum established?", "1967"),
            ("How many original sculptures are in the collection?", "435"),
            ("Where was the museum established?", "Nebraska"),
        ):
            r = index.ask(question, ("one",))
            assert r["answer"] == expected
            c = r["citation"]
            assert c["document_id"] == "one"
            assert TEXT[c["answer_start"] : c["answer_end"]] == expected
            assert TEXT[c["start_char"] : c["end_char"]] == c["quote"]
        assert index.ask("Who designed the museum?", ("one",))["answer"] == "不知道"
        assert index.ask("When was the museum established?", ("one", "two"))["reason"] == "conflict"
        assert index.ask("額定電壓是多少？", ("one",))["answer"] == "3.3 V"


def test_compound_requires_support_for_all_parts(packed):
    with ReadingIndex(packed) as index:
        r = index.ask("When was the museum established and where was the museum established?", ("one",))
        assert [p["answer"] for p in r["parts"]] == ["1967", "Nebraska"]
        incomplete = index.ask("When was the museum established and who financed the museum?", ("one",))
        assert incomplete["reason"] == "incomplete_evidence"
        assert incomplete["answer"] == "不知道" and incomplete["citation"] is None


def test_generation_scope_and_backend_parity(packed):
    with ReadingIndex(packed, native=False, live_probe=False) as portable, ReadingIndex(packed) as current:
        requests = [
            ("When was the museum established?", ("two",)),
            ("Where was the museum established?", ("one",)),
        ]
        assert portable.ask_batch(requests) == current.ask_batch(requests)
        assert current.ask("When was the museum established?", ())["code"] == "invalid_scope"
        packed.delete_document("two")
        for index in (portable, current):
            assert index.ask(*requests[0])["code"] == "stale_index"


def test_candidate_evidence_does_not_depend_on_document_id():
    q = analyze("Who wrote the new manual?")

    def rows(name):
        p = Passage()
        p.add(name, "The editor wrote the new manual. She revised it several times.")
        return [row for _, _, _, row in examples(q, p.select(q))]

    assert rows("different") == rows("opaque")
    assert rows("different") and all(isinstance(v, (float, int)) for r in rows("different") for v in r)


def test_offline_rules_and_no_semantic_retriever(packed, monkeypatch):
    from documa.search import hnsw, retrievers
    from documa.search.e5 import E5Encoder

    def forbidden(*args, **kwargs):
        pytest.fail("External dependency used during offline reading")

    for target, attr in (
        (socket.socket, "connect"),
        (socket, "getaddrinfo"),
        (subprocess, "Popen"),
        (retrievers, "request_candidates"),
        (E5Encoder, "__init__"),
        (hnsw, "vectorize"),
        (hnsw, "search"),
    ):
        monkeypatch.setattr(target, attr, forbidden)
    for name in (
        "openai",
        "anthropic",
        "ollama",
        "torch",
        "transformers",
        "onnxruntime",
        "lightgbm",
        "sklearn",
    ):
        monkeypatch.setitem(sys.modules, name, None)
    profile.cache_clear()
    with ReadingIndex(packed) as index:
        assert index.ask("When was the museum established?", ("one",))["answer"] == "1967"


def test_calibration_and_profile_are_data_only():
    reader = EvidenceReader()
    assert reader.cutoffs["0.8"] < reader.cutoffs["0.9"] < reader.cutoffs["0.99"]
    with pytest.raises(ValueError, match="Choose"):
        EvidenceReader("never-abstain")
    raw = json.loads((Path(__file__).parents[1] / "src/documa/collections/reading_profile.json").read_bytes())
    assert set(raw) == {"version", "source", "frequency", "links", "curve", "threshold", "ranker", "gate"}
    assert raw["threshold"] == reader.cutoffs["0.9"]
    for trees in (raw["ranker"], raw["gate"]):
        for tree in trees:
            for i, node in enumerate(tree):
                if isinstance(node, list):
                    col, threshold, left, right = node
                    assert 0 <= col < 1024 and isinstance(threshold, (int, float))
                    assert i < left < len(tree) and i < right < len(tree)
