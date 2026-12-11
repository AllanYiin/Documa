"""Contract tests for the portable Collection container."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from documa.collections import collection_store
from documa.core.ir_fragments import assemble_ir, fragment_ir, semantic_digest


def _legacy(root: Path) -> tuple[Path, dict]:
    source = root / "legacy"
    relative = Path("documents/doc-fixture/documa.ir.json")
    path = source / relative
    path.parent.mkdir(parents=True)
    assets = path.parent / "assets"
    assets.mkdir()
    (assets / "figure.png").write_bytes(b"fixture image")
    data = {
        "id": "ir-fixture",
        "source_name": "fixture.pdf",
        "parser": "pymupdf",
        "ir_version": "0.2",
        "pages": [
            {
                "id": "page-1", "page_number": 1, "width": 50, "height": 50, "extra": None,
                "blocks": [{"id": "raw-1", "type": "paragraph", "page_number": 1,
                            "text": {"raw_text": "保留原文😀", "normalized_text": "保留原文😀"},
                            "bbox": [1, 2, 3, 4], "spans": [{"id": "span-1", "transcribed": True}]}],
                "images": [],
            },
            {"id": "page-2", "page_number": 2, "width": 50, "height": 50, "blocks": []},
        ],
        "document_blocks": [{"id": "block-1", "type": "paragraph", "source_block_ids": ["raw-1"], "page_refs": [1]}],
        "tables": [],
        "chunks": [],
        "metadata": {"future_field": {"values": [None, 0, "電"]}},
    }
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    original = root / "fixture.pdf"
    original.write_bytes(b"fixture PDF bytes")
    registry = [{
        "document_id": "doc-fixture", "ir_document_id": data["id"], "status": "active",
        "source_path": str(original), "source_name": data["source_name"],
        "content_hash": hashlib.sha256(original.read_bytes()).hexdigest(), "ir_path": relative.as_posix(),
    }]
    (source / "registry.json").write_text(json.dumps({"documents": registry}), encoding="utf-8")
    return source, data


def test_fragments_preserve_empty_null_unknown_and_nested_order():
    payload = {"id": "structured", "pages": [None, [{"future": 42}, {"multi": [1]}], {"images": [], "blocks": [
        {"id": "sources", "spans": [None, {"value": "原文😀"}]}, {"id": "other"},
    ]}], "tables": [], "relations": None, "metadata": {"unknown": []}}
    header, fragments = fragment_ir(payload)
    assert assemble_ir(header, reversed(fragments)) == payload
    with pytest.raises(ValueError, match="ordinals"):
        assemble_ir(header, fragments[:-1])


def test_pack_round_trips_after_moving_without_legacy_directory(tmp_path):
    source, data = _legacy(tmp_path)
    result = collection_store.pack_collection(source, tmp_path / "packed.documa.sqlite3", source_root=tmp_path)
    assert result["document_count"] == 1
    target = tmp_path / "independent.sqlite3"
    shutil.copyfile(result["path"], target)
    source.rename(tmp_path / "hidden")
    (tmp_path / "fixture.pdf").unlink()
    store = collection_store.CollectionStore.open(target)
    exported = store.export_ir("doc-fixture")
    assert semantic_digest(exported) == semantic_digest(data)
    assert store.read_asset("doc-fixture", "assets/figure.png") == b"fixture image"
    assert store.read_original("doc-fixture") == b"fixture PDF bytes"
    with pytest.raises(collection_store.CollectionStoreError, match="destination|Destination"):
        collection_store.pack_collection(source, target)


def test_import_resumes_staging_and_never_publishes_unverified_data(tmp_path, monkeypatch):
    source, data = _legacy(tmp_path)
    target = tmp_path / "portable.sqlite3"
    original = collection_store._checked

    def stop(conn):
        raise OSError("interrupted")

    with monkeypatch.context() as context:
        context.setattr(collection_store, "_checked", stop)
        with pytest.raises(OSError, match="interrupted"):
            collection_store.pack_collection(source, target)
    assert not target.exists()
    stage = tmp_path / f".{target.name}.importing" / "collection.sqlite3"
    with pytest.raises(collection_store.CollectionStoreError, match="verification"):
        collection_store.CollectionStore.open(stage)
    assert collection_store._checked is original
    collection_store.pack_collection(source, target)
    assert collection_store.CollectionStore.open(target).export_ir("doc-fixture") == data


def test_import_rejects_source_changes_without_publishing(tmp_path, monkeypatch):
    source, _ = _legacy(tmp_path)
    target = tmp_path / "stale.sqlite3"
    original = collection_store._assemble

    def change(conn, row):
        ir = source / "documents/doc-fixture/documa.ir.json"
        with ir.open("a", encoding="utf-8") as stream:
            stream.write("\n")
        return original(conn, row)

    monkeypatch.setattr(collection_store, "_assemble", change)
    with pytest.raises(collection_store.CollectionStoreError, match="changed"):
        collection_store.pack_collection(source, target)
    assert not target.exists()


def test_search_and_citation_from_portable_copy(tmp_path):
    from documa.collections.sqlite_index import build_collection_index, search_collection
    from documa.interfaces.tools import read_block_tool, search_blocks_tool, verify_citation_fragments_tool

    source, _ = _legacy(tmp_path)
    assert build_collection_index(source)["status"] == "ok"
    expected = search_collection(source, "保留原文")
    target = tmp_path / "search.documa.sqlite3"
    collection_store.pack_collection(source, target)
    source.rename(tmp_path / "hidden")
    packed = collection_store.CollectionStore.open(target)
    assert packed.search(query="保留原文") == expected
    local = search_blocks_tool("doc-fixture", "保留原文", store_path=str(target))
    assert local["status"] == "ok" and local["results"][0]["block_id"] == "block-1", local
    read = read_block_tool("doc-fixture", "block-1", store_path=str(target))
    assert read["status"] == "ok" and read["content"], read
    verify = verify_citation_fragments_tool("doc-fixture", [
        {"kind": "text", "block_id": "block-1", "quote": "保留原文😀"},
    ], store_path=str(target))
    assert verify["items"][0]["state"] == "verified", verify
    locator = verify["items"][0]["locator"]
    assert locator["page"] == 1 and locator["start_char"] == 0


def test_compact_cursor_and_quotes_follow_the_packed_snapshot(tmp_path, monkeypatch):
    from documa.interfaces.tools import search_collection_batch_tool

    class Counter:
        name = "fixture"

        def count(self, content):
            return len(content.encode("utf-8"))

    monkeypatch.setattr("documa.core.token_counting.get_local_token_counter", lambda: Counter())
    source, data = _legacy(tmp_path)
    for index in range(2, 4):
        data["pages"][0]["blocks"].append({
            "id": f"raw-{index}", "type": "paragraph", "page_number": 1,
            "text": {"raw_text": f"保留原文第{index}筆。"},
        })
        data["document_blocks"].append({
            "id": f"block-{index}", "type": "paragraph", "source_block_ids": [f"raw-{index}"], "page_refs": [1],
        })
    (source / "documents/doc-fixture/documa.ir.json").write_text(json.dumps(data), encoding="utf-8")
    target = tmp_path / "portable.sqlite3"
    collection_store.pack_collection(source, target)
    options = {"questions": [{"question_id": "q", "query": "保留原文"}], "limit": 1,
               "response_profile": "compact", "include_evidence": True, "max_response_tokens": 8192}
    initial = search_collection_batch_tool(store_path=str(target), **options)
    assert initial["status"] == "partial", initial
    assert initial["evidence"] and initial["continuation"]
    copy = tmp_path / "relocated.sqlite3"
    shutil.copyfile(target, copy)
    follow = search_collection_batch_tool(
        store_path=str(copy), cursor=initial["continuation"]["cursor"], **options,
    )
    assert follow["status"] == "partial", follow
    assert initial["evidence"][0]["block_id"] != follow["evidence"][0]["block_id"]
    assert not (tmp_path / ".continuation-key").exists()


def test_packed_incremental_update_and_delete_are_atomic(tmp_path, monkeypatch):
    source, data = _legacy(tmp_path)
    target = tmp_path / "write.documa.sqlite3"
    collection_store.pack_collection(source, target)
    writable = collection_store.CollectionStore.open(target, read_only=False)
    original = writable.list_documents()["documents"][0]
    updated = json.loads(json.dumps(data))
    updated["pages"][0]["blocks"][0]["text"] = {"raw_text": "atomic update marker"}
    before = writable.inspect()["generation"]
    with pytest.raises(collection_store.CollectionStoreError, match="changed"):
        writable.put_document(original, updated, expected_generation=before - 1)

    def interrupt(*_):
        raise OSError("disk full simulation")

    with monkeypatch.context() as context:
        context.setattr(collection_store, "_write_index", interrupt)
        with pytest.raises(OSError, match="disk full"):
            writable.put_document(original, updated, expected_generation=before)
    assert writable.export_ir("doc-fixture") == data
    assert writable.inspect()["generation"] == before
    assert writable.search(query="保留原文")["results"]
    alteration = writable.put_document(original, updated, expected_generation=before)
    assert alteration["generation"] == before + 1
    assert writable.search(query="atomic update marker")["results"]
    assert not writable.search(query="保留原文")["results"]
    assert writable.put_document(original, updated)["updated"] is False
    assert writable.delete_document("doc-fixture")["deleted"]
    assert not writable.search(query="atomic update marker")["results"]
    with pytest.raises(collection_store.CollectionStoreError, match="Unknown document"):
        writable.export_ir("doc-fixture")


def test_vectors_publish_in_the_packed_file_and_follow_committed_generation(tmp_path):
    from documa.collections.local_vectors import ExactVectorRetriever
    from documa.search.retrievers import register_retriever, unregister_retriever

    pytest.importorskip("numpy")
    source, _ = _legacy(tmp_path)
    target = tmp_path / "vectors.documa.sqlite3"
    collection_store.pack_collection(source, target)

    class Encoder:
        signature = "packed-test"
        dimensions = 2

        def segment(self, heading, body):
            return [body]

        def encode_passages(self, values):
            return [[1.0, 0.0] for _ in values]

        def encode_query(self, query):
            return [1.0, 0.0]

    retriever = ExactVectorRetriever(target, Encoder())
    assert retriever.build()["computed"] == 1
    assert retriever.build()["computed"] == 0
    assert target.is_file() and not (tmp_path / "collection_vectors.sqlite3").exists()
    register_retriever("fixture-packed", retriever, external=False)
    try:
        store = collection_store.CollectionStore.open(target, read_only=False)
        result = store.search(query="unrelated English query", retriever="fixture-packed", limit=1)
        assert result["retrieval"]["mode"] == "hybrid", result
        assert result["results"][0]["block_id"] == "block-1"
        store.delete_document("doc-fixture")
        after = store.search(query="unrelated English query", retriever="fixture-packed")
        assert not after["results"]
        assert after["retrieval"]["reason"] == "retriever_index_unavailable"
    finally:
        unregister_retriever("fixture-packed")


def test_snapshot_can_be_read_alone_and_forks_on_first_write(tmp_path, monkeypatch):
    source, data = _legacy(tmp_path)
    original = tmp_path / "working.sqlite3"
    previous = collection_store.pack_collection(source, original)
    target = tmp_path / "copy.sqlite3"
    working = collection_store.CollectionStore.open(original)
    copied = working.snapshot(target)
    assert copied["snapshot"] and copied["index_generation"] == previous["index_generation"]
    source.rename(tmp_path / "hidden")
    copy = collection_store.CollectionStore.open(target, read_only=False)
    assert copy.export_ir("doc-fixture") == data
    with pytest.raises(collection_store.CollectionStoreError, match="Destination exists"):
        working.snapshot(target)
    assert copy.delete_document("doc-fixture", expected_generation=copied["generation"])["deleted"]
    assert copy.inspect()["collection_uuid"] != working.inspect()["collection_uuid"]
    assert working.export_ir("doc-fixture") == data
    with pytest.raises(collection_store.CollectionStoreError, match="writing explicitly"):
        working.delete_document("doc-fixture")

    def interrupt(_):
        raise OSError("interrupted backup")

    monkeypatch.setattr(collection_store, "_checked", interrupt)
    interrupted = tmp_path / "interrupted.sqlite3"
    with pytest.raises(OSError, match="interrupted"):
        working.snapshot(interrupted)
    assert not interrupted.exists()


def test_packed_receipt_revalidates_an_included_original(tmp_path):
    from documa.interfaces.tools import ingest_document_tool, read_block_tool, verify_evidence_tool

    source = tmp_path / "cited.md"
    source.write_text("# Portable\n\nAn included source can be independently revalidated.", encoding="utf-8")
    legacy = tmp_path / "legacy"
    ingested = ingest_document_tool(str(source), store_dir=str(legacy), keyword_provider="ngram")
    assert ingested["status"] == "ok"
    packed = tmp_path / "cited.sqlite3"
    collection_store.pack_collection(legacy, packed, source_root=tmp_path)
    identifier = ingested["document_id"]
    store = collection_store.CollectionStore.open(packed)
    match = store.search(query="independently")["results"][0]
    source.unlink()
    legacy.rename(tmp_path / "hidden")
    item = read_block_tool(identifier, match["block_id"], store_path=str(packed), include_evidence_receipt=True)
    receipt = item["evidence_receipt"]
    assert receipt["verification_state"] == "fresh", receipt
    report = verify_evidence_tool([{"claim_id": "c", "refs": [
        {"receipt": receipt, "ir_path": identifier, "store_path": str(packed)}
    ]}])
    assert report["status"] == "ok" and report["items"][0]["evidence_state"] == "valid", report
    store.close()


def test_migration_preserves_enabled_topics_and_document_routing(tmp_path, monkeypatch):
    from documa.interfaces.tools import (
        index_collection_tool, ingest_document_tool, search_blocks_tool, search_collection_batch_tool,
    )
    from documa.search.sidecar import route_sections, sidecar_path

    class Counter:
        name = "fixture"

        def count(self, content):
            return len(content.encode("utf-8"))

    monkeypatch.setattr("documa.core.token_counting.get_local_token_counter", lambda: Counter())
    original = tmp_path / "routed.md"
    original.write_text("\n\n".join(f"# Rotor {number}\n\nCalibration window {number}." for number in range(8)),
                        encoding="utf-8")
    legacy = tmp_path / "legacy"
    ingested = ingest_document_tool(str(original), store_dir=str(legacy), keyword_provider="ngram")
    assert ingested["status"] == "ok"
    identifier = ingested["document_id"]
    assert index_collection_tool(str(legacy), build_topics=True)["topics"]["state"] == "ready"
    scope = tmp_path / "routed.sqlite3"
    info = collection_store.pack_collection(legacy, scope)
    packed = collection_store.CollectionStore.open(scope)
    routes = packed.route_sections(identifier, ["rotor"], None, generation=info["index_generation"])
    assert routes == route_sections(sidecar_path(ingested["ir_path"]), ["rotor"])
    assert routes
    previous = search_blocks_tool(ingested["ir_path"], "rotor")
    assert search_blocks_tool(identifier, "rotor", store_path=str(scope))["results"] == previous["results"]
    topic = search_collection_batch_tool(
        [{"question_id": "test", "query": "rotor"}], store_path=str(scope), response_profile="compact", route="topics",
    )
    assert topic["items"][0]["status"] in {"hits", "limited"} and not topic.get("warnings"), topic
    assert index_collection_tool(store_path=str(scope), build_topics=False)["topics"]["state"] == "disabled"
    packed.close()


def test_public_transport_schemas_expose_the_packed_store_path():
    import asyncio

    from documa.interfaces import openai_tool_schemas
    from documa.interfaces.mcp_server import create_mcp_server

    async def schemas():
        return {tool.name: tool.model_dump(by_alias=True)["inputSchema"]
                for tool in await create_mcp_server(profile="agent").list_tools()}

    mcp = asyncio.run(schemas())
    function_calling = {
        tool["function"]["name"]: tool["function"]["parameters"]
        for tool in openai_tool_schemas(strict=True)
    }
    for name in ("documa_search_collection", "documa_search_collection_batch", "documa_read_block",
                 "documa_search_blocks", "documa_verify_citation_fragments"):
        assert "store_path" in mcp[name]["properties"]
        assert "store_path" in function_calling[name]["properties"]


def test_packed_neighbor_context_hydrates_without_document_assembly(tmp_path, monkeypatch):
    from documa.interfaces.tools import read_blocks_tool

    class Counter:
        name = "fixture"

        def count(self, content):
            return len(content.encode("utf-8"))

        def truncate(self, content, maximum):
            prefix = content.encode("utf-8")[:maximum].decode("utf-8", errors="ignore")
            return prefix, prefix != content

    monkeypatch.setattr("documa.core.token_counting.get_token_counter", lambda: Counter())
    legacy, raw = _legacy(tmp_path)
    raw["pages"][1]["blocks"].append({
        "id": "raw-2", "type": "paragraph", "page_number": 2, "text": {"raw_text": "neighbor"},
    })
    raw["document_blocks"].append({
        "id": "block-2", "type": "paragraph", "source_block_ids": ["raw-2"],
        "page_refs": [2], "order_index": 2,
    })
    path = legacy / "documents/doc-fixture/documa.ir.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    target = tmp_path / "neighbors.sqlite3"
    collection_store.pack_collection(legacy, target)
    expected = read_blocks_tool(str(path), ["block-1"], context_mode="neighbors")

    def forbidden(*_):
        raise AssertionError("Neighborhood read should not assemble the full document")

    monkeypatch.setattr(collection_store, "_assemble", forbidden)
    packed = read_blocks_tool("doc-fixture", ["block-1"], context_mode="neighbors", store_path=str(target))
    assert packed == expected
    assert len(packed["results"]) == 2
    collection_store.CollectionStore.open(target).close()
