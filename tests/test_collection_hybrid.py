"""The opt-in retriever supplies only candidates; Documa owns the evidence."""

from __future__ import annotations

from contextlib import contextmanager
import json
from pathlib import Path
from threading import Event
from time import perf_counter
from types import SimpleNamespace

import pytest

from documa.collections.sqlite_index import build_collection_index, collection_snapshot, remove_document_index
from documa.interfaces import token_counting
from documa.interfaces.tools import (
    cite_block_tool,
    ingest_document_tool,
    read_block_tool,
    search_collection_tool,
)
from documa.search import retrievers
from documa.collections.local_vectors import ExactVectorRetriever


@pytest.fixture
def collection(tmp_path):
    store = tmp_path / ".documa"
    statements = {
        "target-en": "This accumulator uses very little power to run the vehicle.",
        "target-zh": "蓄電裝置在車輛運行時能減少耗電。",
        "wrong-a": "battery efficiency assessment. 燃油效率 market report.",
        "wrong-b": "Historical battery efficiency estimates. 燃油效率 field data.",
    }
    registered = {}
    for name, text in statements.items():
        source = tmp_path / f"{name}.md"
        source.write_text(text, encoding="utf-8")
        result = ingest_document_tool(
            str(source),
            store_dir=str(store),
            keyword_provider="ngram",
            update_index=False,
        )
        assert result["status"] == "ok", result
        ir = json.loads(
            (store / "documents" / result["document_id"] / "documa.ir.json").read_text(
                encoding="utf-8"
            )
        )
        block_id = next(
            item["id"] for item in ir["document_blocks"] if item["type"] == "paragraph"
        )
        registered[name] = (
            result["document_id"],
            block_id,
            ir["id"],
            result["ir_path"],
        )
    assert build_collection_index(store)["status"] == "ok"
    return str(store), registered


@contextmanager
def registered_retriever(callback):
    class Fixture:
        def retrieve(self, request):
            return callback(request)

    retrievers.register_retriever("fixture", Fixture(), external=False)
    try:
        yield
    finally:
        retrievers.unregister_retriever("fixture")


def _candidate(ref, generation):
    return retrievers.RetrievalCandidate(ref[0], ref[1], generation, ref[2])


def _request(store, query, **options):
    return search_collection_tool(
        query, store_dir=store, max_response_tokens=0, **options
    )


def test_exact_vectors_apply_scope_and_keep_generation_in_sync(collection):
    pytest.importorskip("numpy")
    store, refs = collection
    path = Path(store)

    class Encoder:
        signature = "fixture-v1"
        dimensions = 2
        interrupted = False

        def segment(self, heading, body):
            return [body]

        def encode_passages(self, values):
            if self.interrupted:
                raise RuntimeError("interrupted vector build")
            return [[0.5, 0.5] if "accumulator" in text else [1.0, 0.0] for text in values]

        def encode_query(self, query):
            return [1.0, 0.0]

    encoder = Encoder()
    provider = ExactVectorRetriever(path, encoder)
    first = provider.build()
    assert first["computed"] > 0
    assert provider.build()["computed"] == 0
    target = refs["target-en"][0]
    snapshot = collection_snapshot(path, "default")[0]
    scoped = retrievers.RetrievalRequest("battery efficiency", "default", snapshot, (target,), limit=1)
    assert [candidate.document_id for candidate in provider.retrieve(scoped)] == [target]

    retrievers.register_retriever("local-fixture", provider, external=False)
    try:
        query = _request(store, "battery efficiency", filters={"block_type": ["table"]}, retriever="local-fixture")
        assert query["results"] == [] and query["retrieval"]["received"] == 0
        assert remove_document_index(path, target)["status"] == "ok"
        fallback = _request(store, "battery efficiency", retriever="local-fixture")
        assert fallback["retrieval"]["reason"] == "retriever_index_unavailable"
        rebuilt = provider.build()
        assert rebuilt["removed"] > 0 and rebuilt["computed"] == 0
        assert rebuilt["generation"] != snapshot
        replacement = path.parent / "wrong-b.md"
        replacement.write_text("A new battery efficiency estimate from road testing.", encoding="utf-8")
        ingested = ingest_document_tool(str(replacement), store_dir=store, keyword_provider="ngram")
        assert ingested["status"] == "ok"
        encoder.interrupted = True
        with pytest.raises(RuntimeError, match="interrupted vector build"):
            provider.build()
        stale = _request(store, "battery efficiency", retriever="local-fixture")
        assert stale["retrieval"]["reason"] == "retriever_index_unavailable"
        encoder.interrupted = False
        changed = provider.build()
        assert changed["computed"] == changed["removed"] == 1
        result = _request(store, "battery efficiency", retriever="local-fixture")
        assert refs["wrong-b"][0] not in {hit["document_id"] for hit in result["results"]}
    finally:
        retrievers.unregister_retriever("local-fixture")


def test_optional_retriever_improves_bilingual_recall_and_round_trips_original_text(
    collection,
):
    store, refs = collection
    calls = []

    def retrieve(request):
        calls.append(request)
        name = "target-en" if request.query == "battery efficiency" else "target-zh"
        selected = _candidate(refs[name], request.generation)
        yield selected
        yield selected
        yield _candidate(refs["wrong-a"], "stale-generation")
        yield retrievers.RetrievalCandidate(
            "unknown", "unknown", request.generation, "unknown"
        )
        yield {"doc": name, "body": "Untrusted provider text."}

    filters = {"block_type": ["paragraph"]}
    with registered_retriever(retrieve):
        for query, target in (
            ("battery efficiency", "target-en"),
            ("燃油效率", "target-zh"),
        ):
            lexical = _request(store, query, limit=2, filters=filters)
            assert all(
                row["document_id"] != refs[target][0] for row in lexical["results"]
            )
            hybrid = _request(
                store, query, limit=2, filters=filters, retriever="fixture"
            )
            assert hybrid["retrieval"]["mode"] == "hybrid"
            assert (
                hybrid["retrieval"]["accepted"]
                == hybrid["retrieval"]["duplicates"]
                == 1
            )
            assert hybrid["retrieval"]["discarded"] == 3
            assert (
                hybrid["results"][0]["document_id"] == refs["wrong-a"][0]
                or hybrid["results"][0]["document_id"] == refs["wrong-b"][0]
            )
            evidence = next(
                row
                for row in hybrid["results"]
                if row["document_id"] == refs[target][0]
            )
            _, block, _, ir_path = refs[target]
            assert evidence["block_id"] == block
            read = read_block_tool(ir_path, block, include_evidence_receipt=True)
            cite = cite_block_tool(ir_path, block, include_evidence_receipt=True)
            assert read["status"] == cite["status"] == "ok"
            assert (
                read["evidence_receipt"]["content_digest"]
                == cite["evidence_receipt"]["content_digest"]
            )
            assert "Untrusted provider text" not in json.dumps(
                hybrid, ensure_ascii=False
            )
    assert len(calls) == 2 and all(request.limit == 100 for request in calls)


def test_verified_provider_respects_document_scope_and_metadata_filters(collection):
    store, refs = collection
    allowed, forbidden = refs["target-en"], refs["target-zh"]

    def retrieve(request):
        assert request.document_ids == (allowed[0],)
        yield _candidate(forbidden, request.generation)
        yield _candidate(allowed, request.generation)

    with registered_retriever(retrieve):
        result = _request(
            store,
            "battery",
            retriever="fixture",
            document_ids=[allowed[0]],
            filters={"block_type": ["table"]},
        )
    assert result["results"] == []
    assert result["retrieval"]["reason"] == "no_verified_candidates"
    assert result["retrieval"]["discarded"] == 2


def test_unavailable_and_timed_out_provider_use_the_original_lexical_projection(
    collection, monkeypatch
):
    store, _ = collection
    baseline = _request(store, "battery")
    unknown = _request(store, "battery", retriever="not-configured")
    assert unknown.pop("retrieval")["reason"] == "retriever_unavailable"
    assert unknown == baseline
    release = Event()

    def stalled(_request):
        release.wait(5)
        return []

    monkeypatch.setattr(retrievers, "RETRIEVER_TIMEOUT_SECONDS", 0.03)
    started = perf_counter()
    try:
        with registered_retriever(stalled):
            result = _request(store, "battery", retriever="fixture")
        assert perf_counter() - started < 2
        assert result.pop("retrieval")["reason"] == "retriever_timeout"
        assert result == baseline
    finally:
        release.set()


def test_bounded_hybrid_transport_and_external_authorization(collection):
    store, refs = collection
    target = refs["target-en"]

    class External:
        def retrieve(self, request):
            return [_candidate(target, request.generation)]

    with pytest.raises(ValueError, match="explicit permission"):
        retrievers.register_retriever("external-fixture", External(), external=True)
    counter = token_counting.get_token_counter()
    if counter is None:
        pytest.skip("the test requires a real token counter")
    with registered_retriever(External().retrieve):
        result = search_collection_tool(
            "battery", store_dir=store, retriever="fixture", max_response_tokens=400
        )
    assert result["status"] == "ok", result
    assert (
        counter.count(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
        <= 400
    )


def test_entry_point_is_loaded_only_for_explicit_authorized_retriever(
    collection, monkeypatch
):
    store, refs = collection
    imported = []

    class FactoryProduct:
        def retrieve(self, request):
            return [_candidate(refs["target-en"], request.generation)]

    def load():
        imported.append("load")
        return FactoryProduct

    entry = SimpleNamespace(group="documa.retrievers", name="fixture-entry", load=load)
    monkeypatch.setattr(
        retrievers, "distribution", lambda name: SimpleNamespace(entry_points=[entry])
    )
    configuration = {
        "configured-test": {
            "distribution": "fixture-distribution",
            "entry_point": "fixture-entry",
            "external": True,
            "allow_external_data": False,
        },
    }
    monkeypatch.setenv("DOCUMA_RETRIEVERS", json.dumps(configuration))
    _request(store, "battery")
    assert not imported
    denied = _request(store, "battery", retriever="configured-test")
    assert denied["retrieval"]["reason"] == "retriever_failed"
    assert not imported
    configuration["configured-test"]["allow_external_data"] = True
    monkeypatch.setenv("DOCUMA_RETRIEVERS", json.dumps(configuration))
    authorized = _request(store, "battery", retriever="configured-test")
    assert authorized["retrieval"]["mode"] == "hybrid"
    assert imported == ["load"]
