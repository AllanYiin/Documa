"""Filter semantics shared by in-memory IR search and indexed collections."""

from __future__ import annotations

import asyncio
import json
import sqlite3

import pytest

from documa.cli import main
from documa.collections import registry, sqlite_index
from documa.core.ir import (
    BlockIR,
    BlockType,
    Confidence,
    DocumentBlockIR,
    DocumentBlockType,
    DocumentIR,
    PageIR,
    TextContent,
    to_plain_data,
)
from documa.interfaces import openai_tool_schemas, token_counting
from documa.interfaces.mcp_server import create_mcp_server
from documa.interfaces.tools import load_document, search_blocks_tool, search_collection_tool
from documa.search.sidecar import build_search_sidecar, sidecar_path


@pytest.fixture
def filtered_store(tmp_path):
    store = tmp_path / "local-store"
    pages = [
        PageIR(id=f"p{number}", page_number=number, width=612, height=792)
        for number in (1, 2)
    ]
    specs = [
        ("intro", DocumentBlockType.PARAGRAPH, [(1, Confidence.HIGH, "native")]),
        ("scanned", DocumentBlockType.PARAGRAPH, [(2, Confidence.LOW, "ocr")]),
        (
            "cross",
            DocumentBlockType.PARAGRAPH,
            [(1, Confidence.HIGH, "native"), (2, Confidence.MEDIUM, "ocr")],
        ),
        ("notes", DocumentBlockType.FOOTNOTE, [(2, Confidence.UNKNOWN, None)]),
    ]
    blocks = []
    for number, (name, block_type, pieces) in enumerate(specs, 1):
        refs = []
        for page, grade, origin in pieces:
            source_id = f"source-{name}-{page}"
            refs.append(source_id)
            raw = f"needle 「共同證據」資料 {name} part {page}."
            pages[page - 1].blocks.append(
                BlockIR(
                    id=source_id,
                    type=BlockType.PARAGRAPH,
                    page_number=page,
                    text=TextContent(raw),
                    confidence=grade,
                    metadata={"origin": origin} if origin else {},
                )
            )
        blocks.append(
            DocumentBlockIR(
                id=name,
                type=block_type,
                page_refs=[page for page, _, _ in pieces],
                source_block_ids=refs,
                order_index=number,
                title=name,
            )
        )

    def register(doc_id, document):
        folder = store / "documents" / doc_id
        folder.mkdir(parents=True, exist_ok=True)
        ir_path = folder / "documa.ir.json"
        ir_path.write_text(
            json.dumps(to_plain_data(document), ensure_ascii=False), encoding="utf-8"
        )
        (folder / "ingest.json").write_text(
            json.dumps(
                {
                    "document_id": doc_id,
                    "ir_document_id": document.id,
                    "source_name": document.source_name,
                    "content_hash": doc_id + "-fixture",
                    "status": "active",
                    "ir_path": ir_path.relative_to(store).as_posix(),
                }
            ),
            encoding="utf-8",
        )
        return ir_path

    pdf = register(
        "doc-pdf",
        DocumentIR(
            id="pdf-ir",
            source_name="fixture.pdf",
            parser="pymupdf",
            pages=pages,
            document_blocks=blocks,
            metadata={"languages": ["zh-Hant", "EN"]},
        ),
    )
    structural = register(
        "doc-structure",
        DocumentIR(
            id="structure-ir",
            source_name="fixture.docx",
            parser="docx",
            pages=pages,
            document_blocks=blocks,
            metadata={"languages": ["en"]},
        ),
    )
    assert registry.rebuild_index(store)["status"] == "ok"
    assert sqlite_index.build_collection_index(store)["status"] == "ok"
    return store, pdf, structural


def ids(result):
    assert result["status"] == "ok", result
    return {row["block_id"] for row in result["results"]}


@pytest.mark.parametrize(
    ("conditions", "expected"),
    [
        ({"page": {"min": 2, "max": 2}}, {"scanned", "cross", "notes"}),
        ({"page": {"max": 1}}, {"intro", "cross"}),
        ({"page": {"min": 3}}, set()),
        (
            {"block_type": ["paragraph", "footnote"], "doc_region": ["footnote"]},
            {"notes"},
        ),
        ({"min_confidence": 0.5}, {"intro", "cross"}),
        ({"min_confidence": 0}, {"intro", "scanned", "cross"}),
        ({"language": ["ZH-hant", "de"]}, {"intro", "scanned", "cross", "notes"}),
        ({"ocr": True}, {"scanned", "cross"}),
        ({"ocr": False}, {"intro"}),
        (
            {
                "ocr": True,
                "page": {"min": 2},
                "block_type": ["paragraph"],
                "min_confidence": 0.5,
            },
            {"cross"},
        ),
    ],
)
def test_same_filter_matches_in_memory_and_sql(filtered_store, conditions, expected):
    store, pdf, _ = filtered_store
    direct = search_blocks_tool(str(pdf), "needle", filters=conditions)
    indexed = search_collection_tool(
        "needle", store_dir=str(store), filters=conditions, document_ids=["doc-pdf"]
    )
    assert ids(direct) == ids(indexed) == expected


def test_page_lookup_uses_current_generation_or_falls_back(filtered_store):
    store, _, _ = filtered_store
    options = {"filters": {"page": {"min": 2, "max": 2}, "language": ["zh-Hant"]}, "limit": 1}

    def search_page():
        first = search_collection_tool("needle", store_dir=str(store), **options)
        assert first["status"] == "ok" and first["has_more"]
        second = search_collection_tool("needle", store_dir=str(store), cursor=first["next_cursor"], **options)
        return ids(first), ids(second), first["has_more"], second["has_more"]

    expected = search_page()
    with sqlite3.connect(sqlite_index.index_path(store)) as conn:
        generation, lookup = conn.execute(
            "SELECT generation, filter_lookup_generation FROM collections"
        ).fetchone()
        assert generation == lookup
        # A v5 writer that predates the lookup tables changes only the
        # generation when it publishes an update.
        conn.execute("UPDATE collections SET generation='legacy-write'")
        conn.execute("DELETE FROM block_filter_pages")
        conn.execute("DELETE FROM block_filter_languages")

    assert search_page() == expected
    assert sqlite_index.build_collection_index(store)["status"] == "ok"
    assert search_page() == expected


def test_document_projection_preserves_search_and_ignores_stale_index(filtered_store, monkeypatch):
    _, pdf, _ = filtered_store
    queries = [
        {"query": "needle", "filters": {"page": {"min": 2}}, "limit": 1},
        {"query": '"共同證據」資料"', "response_profile": "debug"},
        {"query": "paragraph", "fields": ["type"], "search_body": False},
    ]
    before = [search_blocks_tool(str(pdf), **query) for query in queries]
    build_search_sidecar(load_document(pdf), sidecar_path(pdf), ir_path=pdf)
    doc_loads = []

    def tracked_load(path):
        doc_loads.append(path)
        return load_document(path)

    monkeypatch.setattr("documa.interfaces.tools.load_document", tracked_load)
    assert [search_blocks_tool(str(pdf), **query) for query in queries] == before
    assert not doc_loads

    assert search_blocks_tool(str(pdf), "共同")["total_matches"] > 0
    assert doc_loads == [pdf]
    with pdf.open("a", encoding="utf-8") as stream:
        stream.write("\n")
    assert search_blocks_tool(str(pdf), "needle")["total_matches"] > 0
    assert doc_loads == [pdf, pdf]


def test_structural_positions_do_not_satisfy_physical_page_filters(filtered_store):
    store, _, structural = filtered_store
    filters = {"page": {"min": 1}}
    assert ids(search_blocks_tool(str(structural), "needle", filters=filters)) == set()
    assert (
        ids(
            search_collection_tool(
                "needle",
                store_dir=str(store),
                filters=filters,
                document_ids=["doc-structure"],
            )
        )
        == set()
    )
    assert ids(
        search_blocks_tool(
            str(structural), "「共同證據」", filters={"language": ["en"]}
        )
    )
    assert ids(
        search_collection_tool(
            "「共同證據」", store_dir=str(store), filters={"language": ["en"]}
        )
    )


@pytest.mark.parametrize(
    "invalid",
    [
        [],
        {"unknown": True},
        {"page": {}},
        {"page": {"min": 3, "max": 2}},
        {"page": {"min": False}},
        {"page": {"max": 0}},
        {"block_type": []},
        {"doc_region": ["nowhere"]},
        {"ocr": 0},
        {"language": ["zh；invalid"]},
        {"min_confidence": True},
        {"min_confidence": float("nan")},
        {"min_confidence": float("inf")},
        {"min_confidence": -0.1},
    ],
)
def test_invalid_filters_return_structured_errors(filtered_store, invalid):
    store, pdf, _ = filtered_store
    for result in (
        search_blocks_tool(str(pdf), "needle", filters=invalid),
        search_collection_tool("needle", store_dir=str(store), filters=invalid),
    ):
        assert result["code"] == "SEARCH_FILTERS_INVALID", result


def test_tail_cursor_binds_conditions_query_and_collection_generation(filtered_store):
    store, pdf, _ = filtered_store

    def direct(**kwargs):
        return search_blocks_tool(str(pdf), "needle", limit=1, **kwargs)

    def indexed(**kwargs):
        return search_collection_tool(
            "needle", store_dir=str(store), document_ids=["doc-pdf"], limit=1, **kwargs
        )

    conditions = {"block_type": ["paragraph"], "language": ["zh-Hant", "en"]}
    for search in (direct, indexed):
        first = search(filters=conditions)
        assert first["has_more"] and first["next_cursor"]
        page2 = search(
            filters={"language": ["EN", "zh-hant"], "block_type": ["paragraph"]},
            cursor=first["next_cursor"],
        )
        page3 = search(filters=conditions, cursor=page2["next_cursor"])
        assert len(ids(first) | ids(page2) | ids(page3)) == 3
        assert not page3["has_more"] and "next_cursor" not in page3
        wrong = search(filters={"ocr": True}, cursor=first["next_cursor"])
        assert wrong["code"] == "SEARCH_CURSOR_INVALID"
    indexed_first = indexed(filters=conditions)
    assert indexed(
        filters=conditions, cursor=indexed_first["next_cursor"], allow_any_term=False
    )["code"] == "SEARCH_CURSOR_INVALID"
    assert sqlite_index.build_collection_index(store)["status"] == "ok"
    assert (
        indexed(filters=conditions, cursor=indexed_first["next_cursor"])["code"]
        == "SEARCH_CURSOR_INVALID"
    )
    direct_first = direct(filters=conditions)
    pdf.write_text(pdf.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    assert (
        direct(filters=conditions, cursor=direct_first["next_cursor"])["code"]
        == "SEARCH_CURSOR_INVALID"
    )


def test_cli_structured_errors_and_legacy_index_rebuild(filtered_store, capsys):
    store, pdf, _ = filtered_store
    assert (
        main(["search-blocks", str(pdf), "--query", "needle", "--filters-json", "{"])
        == 1
    )
    assert json.loads(capsys.readouterr().out)["code"] == "SEARCH_FILTERS_INVALID"
    assert (
        main(
            [
                "search-blocks",
                str(pdf),
                "--query",
                "needle",
                "--filters-json",
                '{"ocr": false}',
            ]
        )
        == 0
    )
    assert ids(json.loads(capsys.readouterr().out)) == {"intro"}
    with sqlite3.connect(sqlite_index.index_path(store)) as conn:
        conn.execute("UPDATE collections SET index_version='4', generation=NULL")
    legacy = search_collection_tool("needle", store_dir=str(store))
    assert legacy["status"] == "ok"
    out = search_collection_tool("needle", store_dir=str(store), filters={"ocr": True})
    assert (
        out["code"] == "COLLECTION_INDEX_VERSION_OUTDATED"
        and "index-collection" in out["message"]
    )
    assert sqlite_index.build_collection_index(store)["status"] == "ok"
    assert (
        search_collection_tool("needle", store_dir=str(store), filters={"ocr": True})[
            "status"
        ]
        == "ok"
    )


def test_filtered_cursor_resumes_after_results_dropped_by_payload_budget(
    filtered_store,
):
    store, pdf, _ = filtered_store
    counter = token_counting.get_token_counter()
    if counter is None:
        pytest.skip("the test requires a real token counter")
    filters = {"language": ["zh-hant"]}

    def single(**kwargs):
        return search_blocks_tool(str(pdf), "needle", filters=filters, **kwargs)

    def collection(**kwargs):
        return search_collection_tool(
            "needle",
            store_dir=str(store),
            document_ids=["doc-pdf"],
            filters=filters,
            **kwargs,
        )

    for search in (single, collection):
        expected = ids(search(max_response_tokens=0))
        first = search(max_response_tokens=320)
        assert first["status"] == "ok", first
        assert first["has_more"] and first["next_cursor"], first
        assert (
            counter.count(json.dumps(first, ensure_ascii=False, separators=(",", ":")))
            <= 320
        )
        second = search(cursor=first["next_cursor"], max_response_tokens=0)
        assert not (ids(first) & ids(second))
        assert ids(first) | ids(second) == expected


def test_filter_schema_reuses_typed_constraints_in_mcp_and_openai(filtered_store):
    store, pdf, _ = filtered_store

    async def read_mcp_schema():
        return {
            tool.name: tool.model_dump(by_alias=True)["inputSchema"]
            for tool in await create_mcp_server(profile="agent").list_tools()
        }

    mcp = asyncio.run(read_mcp_schema())
    strict = {
        tool["function"]["name"]: tool["function"]["parameters"]
        for tool in openai_tool_schemas(strict=True)
    }
    fields = {"page", "block_type", "doc_region", "min_confidence", "language", "ocr"}
    for name in ("documa_search_blocks", "documa_search_collection"):
        mcp_filter = mcp[name]["properties"]["filters"]
        assert mcp_filter["additionalProperties"] is False
        assert set(mcp_filter["properties"]) == fields
        strict_filter = strict[name]["properties"]["filters"]
        assert set(strict_filter["required"]) == fields
        assert set(strict_filter["properties"]["page"]["required"]) == {"min", "max"}
    nullable = {
        "page": {"min": 2, "max": None},
        "block_type": None,
        "doc_region": None,
        "min_confidence": None,
        "language": None,
        "ocr": None,
    }
    assert ids(search_blocks_tool(str(pdf), "needle", filters=nullable)) == {
        "cross",
        "notes",
        "scanned",
    }
    assert ids(
        search_collection_tool("needle", store_dir=str(store), filters=nullable)
    ) == {"cross", "notes", "scanned"}


def test_grouped_filtered_search_pages_documents(filtered_store):
    store, _, _ = filtered_store
    options = {
        "store_dir": str(store),
        "filters": {"language": ["en"], "block_type": ["paragraph"]},
        "group_by_document": True,
        "limit": 1,
    }
    first = search_collection_tool("needle", **options)
    second = search_collection_tool("needle", **options, cursor=first["next_cursor"])
    assert first["results"][0]["hits"] == second["results"][0]["hits"] == 3
    assert {
        first["results"][0]["document_id"],
        second["results"][0]["document_id"],
    } == {"doc-pdf", "doc-structure"}
    assert not second["has_more"]
