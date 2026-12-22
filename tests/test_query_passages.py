"""Portable checks for passage lookup and the public NoRAG entry points."""

import asyncio
import json

import pytest

from benchmarks.answer_index.blind import pack
from documa.cli import main
from documa.collections import CascadeIndex, CollectionStore, FactIndex, IntervalIndex, ReadingIndex, scan_collection_literals
from documa.core import token_counting
from documa.interfaces import call_documa_tool, openai_tool_schemas, query_passages_tool
from documa.interfaces.mcp_server import create_mcp_server


@pytest.fixture
def store(tmp_path, monkeypatch):
    class Counter:
        name = "fixture"

        def count(self, text):
            return len(text)

        def truncate(self, text, maximum):
            return text[:maximum], len(text) > maximum

    monkeypatch.setattr(token_counting, "get_local_token_counter", Counter)
    path = pack(tmp_path, {
        "a": ["shared anchor", "ＦＬＥＸi-\nble  Circuit", "額定電壓：3.3 V",
              "shared baseline", "shared variant", "shared protocol", "needle " * 200],
        "b": ["shared unrelated", "flexible circuit", "額定電壓：5 V"],
    })
    # Only PDF adapters provide physical pages. Leave b as structural text.
    with CollectionStore.open(path, read_only=False) as packed:
        payload = packed.export_ir("a")
        payload.update(parser="pymupdf", source_name="a.pdf")
        entry = json.loads((tmp_path / "registry.json").read_bytes())["documents"][0]
        packed.put_document({**entry, "source_name": "a.pdf"}, payload)
    return str(path)


@pytest.mark.parametrize("index_type", [FactIndex, ReadingIndex, CascadeIndex, IntervalIndex])
def test_public_answer_indexes_preserve_scope_and_refusal(store, index_type):
    if index_type is IntervalIndex:
        pytest.importorskip("documa.collections._intervals")
    with CollectionStore.open(store) as packed, index_type(packed) as index:
        answer, conflict = index.ask_batch([("額定電壓是多少？", ("a",)), ("額定電壓是多少？", ("a", "b"))])
        assert answer["answer"] == "3.3 V" and answer["citation"]["source_block_id"] == "b2"
        assert conflict["status"] == "unknown" and conflict["answer"] == "不知道"


@pytest.mark.parametrize("kwargs", [
    {"page": 1}, {"page": 1, "document_id": " "}, {"page": 0, "document_id": "a"},
    {"page": True, "document_id": "a"}, {"offset": -1}, {"offset": False},
])
def test_invalid_scope_never_broadens_search(kwargs):
    assert query_passages_tool("missing", "shared", **kwargs)["code"] == "INVALID_QUERY"


def test_absent_store_or_document_and_zero_hits_are_distinct(store):
    assert query_passages_tool(store + ".missing", "shared")["code"] == "COLLECTION_NOT_FOUND"
    assert query_passages_tool(store, "shared", "unknown")["code"] == "DOCUMENT_ID_NOT_FOUND"
    assert query_passages_tool(store, " ")["code"] == "INVALID_QUERY"
    result = query_passages_tool(store, "shared nonexistent")
    assert result["status"] == "ok" and result["evidence"] == [] and result["next_offset"] is None


def test_page_scope_paging_cli_and_full_ids(store, capsys):
    assert main(["query-passages", "--store-path", store, "--query", "shared",
                 "--document-id", "a", "--page", "1"]) == 0
    first = json.loads(capsys.readouterr().out)
    assert len(first["evidence"]) == first["next_offset"] == 3
    second = call_documa_tool("documa_query_passages", {
        "store_path": store, "query": "shared", "document_id": "a", "page": 1, "offset": 3,
    })["structuredContent"]
    assert second["next_offset"] is None and second["generation"] == first["generation"]
    rows = first["evidence"] + second["evidence"]
    assert {item["block_id"] for item in rows} == {"db_a_b0", "db_a_b3", "db_a_b4", "db_a_b5"}
    assert all(item["document_id"] == "a" and item["page_refs"] == [1] for item in rows)
    assert not query_passages_tool(store, "shared", "a", page=2)["evidence"]
    assert not query_passages_tool(store, "shared", "b", page=1)["evidence"]
    assert second["search_ms"] >= 0 and second["read_ms"] >= 0


def test_one_snapshot_one_read_per_document_and_original_order(store, monkeypatch):
    original = CollectionStore.read_document_at
    reads = []

    def read(self, conn, doc, ids):
        assert conn.in_transaction
        reads.append((conn, doc, ids))
        return original(self, conn, doc, ids)

    def search(self, conn, **options):
        assert options["allow_any_term"] is False
        assert options["filters"] == {"block_type": ["paragraph", "table"], "doc_region": ["body", "appendix"]}
        reads.append((conn, None, []))
        return {"status": "ok", "match_mode": "all_terms", "has_more": False, "results": [
            {"registry_document_id": doc, "block_id": block, "source_name": doc + ".txt"}
            for doc, block in (("a", "db_a_b0"), ("b", "db_b_b0"), ("a", "db_a_b4"))
        ]}

    monkeypatch.setattr(CollectionStore, "search_at", search)
    monkeypatch.setattr(CollectionStore, "read_document_at", read)
    result = query_passages_tool(store, "shared")
    assert [row["content"] for row in result["evidence"]] == ["shared anchor", "shared unrelated", "shared variant"]
    assert len({conn for conn, _, _ in reads}) == 1
    assert [doc for _, doc, _ in reads] == [None, "a", "b"]


def test_missing_read_cannot_become_a_zero_hit_or_a_partial_answer(store, monkeypatch):
    original = CollectionStore.read_document_at
    monkeypatch.setattr(CollectionStore, "read_document_at", lambda s, c, d, ids: original(s, c, d, ids[:1]))
    assert query_passages_tool(store, "shared", "a")["code"] == "EVIDENCE_NOT_RETURNED"


def test_normalized_literal_keeps_original_and_respects_boundaries(store):
    result = query_passages_tool(store, "flexible circuit", "a", page=1, normalized=True)
    assert [r["content"] for r in result["evidence"]] == ["ＦＬＥＸi-\nble  Circuit"]
    assert not query_passages_tool(store, "flexible circuit", "a", page=2, normalized=True)["evidence"]
    assert not query_passages_tool(store, "anchorflexible", normalized=True)["evidence"]
    assert len(query_passages_tool(store, "flexiblecircuit", normalized=True)["evidence"]) == 2
    assert query_passages_tool(store, "shared", normalized=True)["next_offset"] == 3
    assert len(query_passages_tool(store, "shared", normalized=True, offset=3)["evidence"]) == 2


def test_broad_scan_reports_boundary_leads_separately_and_never_joins_documents(store):
    with CollectionStore.open(store, read_only=False) as packed:
        terms = ["flexible-circuit", "anchorflexible", "needle shared", "missing"]
        scan = scan_collection_literals(packed, terms)
        assert scan["documents_scanned"] == 2 and scan["blocks_scanned"] == 10
        assert scan["items"]["flexible-circuit"]["matching_blocks"] == 2
        boundary = scan["items"]["anchorflexible"]
        assert boundary["matching_blocks"] == 0 and boundary["boundary_hits"] == 1
        assert boundary["locations"][0]["previous_block_id"] == "db_a_b0"
        assert not scan["items"]["needle shared"]["locations"]
        assert not scan["items"]["missing"]["locations"]
        assert scan_collection_literals(packed, ["---"])["code"] == "INVALID_QUERY"
        assert scan_collection_literals(packed, terms, document_id="bad")["code"] == "DOCUMENT_ID_NOT_FOUND"
        packed.delete_document("b")
        again = scan_collection_literals(packed, terms)
        assert again["generation"] != scan["generation"] and again["documents_scanned"] == 1
        assert again["items"]["flexible-circuit"]["matching_blocks"] == 1


def test_local_counter_and_truncation(store, monkeypatch):
    monkeypatch.setattr(token_counting, "get_token_counter", lambda: pytest.fail("remote-capable counter"))
    row = query_passages_tool(store, "needle")["evidence"][0]
    assert row["truncated"] and row["continuation"]["block_id"] == row["block_id"]
    monkeypatch.setattr(token_counting, "get_local_token_counter", lambda: None)
    assert query_passages_tool(store, "needle")["code"] == "TOKEN_COUNTER_UNAVAILABLE"


def test_mcp_and_function_schemas():
    name = "documa_query_passages"
    mcp = asyncio.run(create_mcp_server(profile="agent").list_tools())
    schema = next(t.model_dump(by_alias=True)["inputSchema"] for t in mcp if t.name == name)
    tools = [t["function"] for t in openai_tool_schemas(strict=True)]
    direct = next(t["parameters"] for t in tools if t["name"] == name)
    assert set(direct["properties"]) == set(schema["properties"]) == {
        "store_path", "query", "document_id", "page", "offset", "normalized",
    }
