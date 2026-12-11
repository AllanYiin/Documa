import json
import sys
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest import mock

from documa.collections import registry as registry_store
from documa.cli import main
from documa.collections.sqlite_index import build_collection_index, search_collection, store_collection_health
from documa.interfaces import call_documa_tool, list_documa_tools
from documa.core.response_budget import compact_json
from documa.core.ir import (
    BlockIR,
    BlockType,
    DocumentBlockIR,
    DocumentBlockType,
    DocumentIR,
    PageIR,
    TextContent,
    to_plain_data,
)


def _write_document(
    store: Path,
    document_id: str,
    ir_document_id: str,
    source_name: str,
    body: str,
    *,
    status: str = "active",
    blocks: list[dict] | None = None,
    metadata: dict | None = None,
) -> None:
    """Write a synthetic registry document.

    ``blocks`` overrides the default single-block layout: each entry is a dict
    with optional keys id/title/body/keywords (body required).
    """
    specs = blocks or [
        {
            "id": "target-block",
            "title": f"{source_name} section",
            "body": body,
            "keywords": ["alpha", "needle"],
        }
    ]
    sources = []
    document_blocks = []
    for index, spec in enumerate(specs, start=1):
        source = BlockIR(
            id=f"{document_id}-source-{index}",
            type=BlockType.PARAGRAPH,
            page_number=1,
            text=TextContent(spec["body"]),
            bbox=(40, 40 + index * 40, 220, 70 + index * 40),
            order_index=index,
        )
        sources.append(source)
        document_blocks.append(
            DocumentBlockIR(
                id=spec.get("id") or f"block-{index}",
                type=DocumentBlockType.PARAGRAPH,
                title=spec.get("title"),
                source_block_ids=[source.id],
                page_refs=[1],
                bbox_refs=[(40, 40 + index * 40, 220, 70 + index * 40)],
                text_preview=spec["body"][:80],
                content_hash=f"{document_id}-hash-{index}",
                order_index=index,
                metadata={"keyword_terms": spec.get("keywords", [])},
            )
        )
    doc = DocumentIR(
        id=ir_document_id,
        source_name=source_name,
        pages=[PageIR(id=f"{document_id}-page", page_number=1, width=400, height=500, blocks=sources)],
        document_blocks=document_blocks,
        metadata=metadata or {},
    )

    doc_dir = store / "documents" / document_id
    doc_dir.mkdir(parents=True)
    ir_rel = Path("documents") / document_id / "documa.ir.json"
    ir_path = store / ir_rel
    ir_path.write_text(json.dumps(to_plain_data(doc), ensure_ascii=False), encoding="utf-8")
    ingest = {
        "document_id": document_id,
        "source_path": str((store / f"{source_name}.md").resolve().as_posix()),
        "source_name": source_name,
        "content_hash": f"{document_id}-content",
        "ir_path": ir_rel.as_posix(),
        "ir_document_id": ir_document_id,
        "status": status,
        "superseded_by": None,
    }
    (doc_dir / "ingest.json").write_text(json.dumps(ingest, ensure_ascii=False), encoding="utf-8")


class CollectionIndexTests(unittest.TestCase):
    def test_builds_default_collection_from_active_registry_documents(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / ".documa"
            _write_document(store, "doc-active-a", "ir-a", "alpha.md", "alpha needle revenue")
            _write_document(store, "doc-active-b", "ir-b", "beta.md", "beta needle risk")
            _write_document(store, "doc-old", "ir-old", "old.md", "old needle text", status="superseded")
            registry_store.rebuild_index(store)

            indexed = build_collection_index(store)
            result = search_collection(store, query="needle", limit=10)

            self.assertEqual(indexed["status"], "ok")
            self.assertEqual(indexed["collection_id"], "default")
            self.assertEqual(indexed["document_count"], 2)
            self.assertEqual(indexed["block_count"], 2)
            self.assertEqual(result["status"], "ok")
            self.assertEqual(result["result_count"], 2)
            self.assertEqual({item["registry_document_id"] for item in result["results"]}, {"doc-active-a", "doc-active-b"})
            self.assertNotIn("doc-old", {item["registry_document_id"] for item in result["results"]})

    def test_results_are_citation_ready_and_use_registry_document_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / ".documa"
            _write_document(store, "doc-active-a", "ir-a", "alpha.md", "unique collection needle")
            registry_store.rebuild_index(store)
            build_collection_index(store)

            result = search_collection(store, query="unique", limit=5)
            hit = result["results"][0]

            self.assertEqual(hit["registry_document_id"], "doc-active-a")
            self.assertEqual(hit["block_id"], "target-block")
            # Lean rows: the read pair is (registry_document_id, block_id);
            # ir_document_id/bbox_refs/read_ref duplication was removed.
            self.assertNotIn("ir_document_id", hit)
            self.assertNotIn("read_ref", hit)
            self.assertEqual(hit["page_refs"], [1])
            self.assertEqual(hit["citation_string"], "[alpha.md, PDF p.1]")
            self.assertIn("unique", hit["snippet"])

    def test_title_hits_outrank_body_hits_across_documents(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / ".documa"
            _write_document(
                store,
                "doc-title-hit",
                "ir-title",
                "title.md",
                "",
                blocks=[{"id": "b1", "title": "solvency buffer overview", "body": "unrelated body text here."}],
            )
            _write_document(
                store,
                "doc-body-hit",
                "ir-body",
                "body.md",
                "",
                blocks=[{"id": "b1", "title": "chapter two", "body": "the solvency margin is described in this body."}],
            )
            registry_store.rebuild_index(store)
            build_collection_index(store)

            result = search_collection(store, query="solvency", limit=10)

            self.assertEqual(result["result_count"], 2)
            # Weighted bm25: a title hit must outrank a body hit.
            self.assertEqual(result["results"][0]["registry_document_id"], "doc-title-hit")

    def test_document_ids_scopes_search_and_rejects_invalid_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / ".documa"
            _write_document(store, "doc-a", "ir-a", "a.md", "shared needle in document a")
            _write_document(store, "doc-b", "ir-b", "b.md", "shared needle in document b")
            registry_store.rebuild_index(store)
            build_collection_index(store)

            scoped = search_collection(store, query="shared", document_ids=["doc-b"])
            invalid_empty = search_collection(store, query="shared", document_ids=[])
            invalid_blank = search_collection(store, query="shared", document_ids=["doc-a", " "])

            self.assertEqual(scoped["result_count"], 1)
            self.assertEqual(scoped["results"][0]["registry_document_id"], "doc-b")
            self.assertEqual(invalid_empty["code"], "DOCUMENT_IDS_INVALID")
            self.assertEqual(invalid_blank["code"], "DOCUMENT_IDS_INVALID")

    def test_per_document_limit_caps_exactly_with_paging(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / ".documa"
            for doc_index in ("a", "b"):
                _write_document(
                    store,
                    f"doc-{doc_index}",
                    f"ir-{doc_index}",
                    f"{doc_index}.md",
                    "",
                    blocks=[
                        {"id": f"b{n}", "body": f"cluster needle occurrence {n} in document {doc_index}"}
                        for n in range(1, 4)
                    ],
                )
            registry_store.rebuild_index(store)
            build_collection_index(store)

            first = search_collection(store, query="cluster", limit=2, per_document_limit=1)
            second = search_collection(store, query="cluster", limit=2, offset=1, per_document_limit=1)

            # Exactly one hit per document; both documents represented.
            self.assertEqual(first["result_count"], 2)
            self.assertEqual(
                {row["registry_document_id"] for row in first["results"]},
                {"doc-a", "doc-b"},
            )
            self.assertFalse(first["has_more"])
            # Paging over the capped set stays exact (no over-fetch heuristics).
            self.assertEqual(second["result_count"], 1)
            self.assertFalse(second["has_more"])

    def test_group_by_document_returns_rollups_with_exact_hit_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / ".documa"
            _write_document(
                store,
                "doc-many",
                "ir-many",
                "many.md",
                "",
                blocks=[
                    {"id": f"b{n}", "body": f"rollup needle occurrence {n}"} for n in range(1, 6)
                ],
            )
            _write_document(
                store,
                "doc-one",
                "ir-one",
                "one.md",
                "",
                blocks=[{"id": "b1", "body": "one rollup needle here"}],
            )
            registry_store.rebuild_index(store)
            build_collection_index(store)

            grouped = search_collection(store, query="rollup", group_by_document=True, limit=10)

            self.assertTrue(grouped["group_by_document"])
            self.assertEqual(grouped["document_count"], 2)
            by_id = {item["registry_document_id"]: item for item in grouped["results"]}
            many = by_id["doc-many"]
            # hit_count is exact even though top_blocks is capped at three.
            self.assertEqual(many["hit_count"], 5)
            self.assertEqual(len(many["top_blocks"]), 3)
            self.assertEqual(many["total_blocks"], 5)
            self.assertEqual(many["page_count"], 1)
            self.assertIn("block_id", many["top_blocks"][0])
            self.assertNotIn("registry_document_id", many["top_blocks"][0])
            self.assertEqual(by_id["doc-one"]["hit_count"], 1)

    def test_group_by_document_pages_over_documents(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / ".documa"
            for name in ("a", "b", "c"):
                _write_document(store, f"doc-{name}", f"ir-{name}", f"{name}.md", f"paged needle in {name}")
            registry_store.rebuild_index(store)
            build_collection_index(store)

            first = search_collection(store, query="paged", group_by_document=True, limit=2)
            second = search_collection(store, query="paged", group_by_document=True, limit=2, offset=2)

            self.assertEqual(first["document_count"], 2)
            self.assertTrue(first["has_more"])
            self.assertEqual(second["document_count"], 1)
            self.assertFalse(second["has_more"])
            seen = {item["registry_document_id"] for item in first["results"]} | {
                item["registry_document_id"] for item in second["results"]
            }
            self.assertEqual(seen, {"doc-a", "doc-b", "doc-c"})

    def test_v2_documents_table_gains_aggregate_columns_without_crashing(self):
        import sqlite3

        from documa.collections import sqlite_index

        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / ".documa"
            store.mkdir(parents=True)
            # Simulate a v2-era index: documents table without aggregate columns.
            raw = sqlite3.connect(sqlite_index.index_path(store))
            try:
                raw.execute(
                    """
                    CREATE TABLE documents (
                      collection_id TEXT NOT NULL,
                      registry_document_id TEXT NOT NULL,
                      ir_path TEXT NOT NULL,
                      status TEXT NOT NULL,
                      updated_at TEXT NOT NULL,
                      PRIMARY KEY (collection_id, registry_document_id)
                    )
                    """
                )
                raw.commit()
            finally:
                raw.close()
            conn = sqlite_index._connect(store)
            try:
                sqlite_index._init_schema(conn)
                columns = {row["name"] for row in conn.execute("PRAGMA table_info(documents)")}
            finally:
                conn.close()

            self.assertIn("block_count", columns)
            self.assertIn("page_count", columns)

    def test_snippets_center_on_the_query_hit(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / ".documa"
            filler = "background sentence with ordinary words. " * 12  # >400 chars of no-hit prefix
            _write_document(
                store,
                "doc-deep",
                "ir-deep",
                "deep.md",
                "",
                blocks=[{"id": "b1", "body": filler + "the buried-needle appears only here at the end."}],
            )
            registry_store.rebuild_index(store)
            build_collection_index(store)

            result = search_collection(store, query="buried-needle", limit=5)

            snippet = result["results"][0]["snippet"]
            # A 240-char prefix would miss the hit entirely; the window must
            # center on it and mark the elided prefix.
            self.assertIn("buried-needle", snippet)
            self.assertTrue(snippet.startswith("…"))

    def test_cjk_snippets_center_on_the_hit(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / ".documa"
            filler = "這是一段與查詢完全無關的背景敘述文字。" * 20
            _write_document(
                store,
                "doc-zh-deep",
                "ir-zh-deep",
                "zh-deep.md",
                "",
                blocks=[{"id": "b1", "body": filler + "資本緩衝要求出現在文件很後面的位置。"}],
            )
            registry_store.rebuild_index(store)
            build_collection_index(store)

            result = search_collection(store, query="資本緩衝", limit=5)

            snippet = result["results"][0]["snippet"]
            self.assertIn("資本緩衝", snippet)
            self.assertTrue(snippet.startswith("…"))

    def test_multi_term_queries_require_all_terms_before_falling_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / ".documa"
            _write_document(store, "doc-both", "ir-both", "both.md", "capital buffer requirement details")
            _write_document(store, "doc-partial", "ir-partial", "partial.md", "requirement only appears here")
            registry_store.rebuild_index(store)
            build_collection_index(store)

            strict = search_collection(store, query="capital requirement", limit=10)
            fallback = search_collection(store, query="capital nonexistent-term", limit=10)
            strict_miss = search_collection(
                store, query="capital nonexistent-term", limit=10, allow_any_term=False
            )

            # Both terms present -> only the document containing both matches.
            self.assertEqual(strict["match_mode"], "all_terms")
            self.assertEqual(strict["result_count"], 1)
            self.assertEqual(strict["results"][0]["registry_document_id"], "doc-both")
            # One term matches nothing -> degrade to any-term and say so.
            self.assertEqual(fallback["match_mode"], "any_term")
            self.assertEqual(fallback["result_count"], 1)
            self.assertEqual(fallback["results"][0]["registry_document_id"], "doc-both")
            self.assertEqual(strict_miss["match_mode"], "all_terms")
            self.assertEqual(strict_miss["results"], [])
            self.assertFalse(strict_miss["has_more"])

            with mock.patch("sys.stdout", new_callable=StringIO) as stdout:
                exit_code = main(
                    ["search-collection", "--store-dir", str(store), "--query",
                     "capital nonexistent-term", "--no-any-term-fallback"]
                )
            self.assertEqual(exit_code, 0)
            self.assertEqual(json.loads(stdout.getvalue())["results"], [])

    def test_quoted_phrases_match_adjacent_terms_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / ".documa"
            _write_document(store, "doc-phrase", "ir-phrase", "phrase.md", "capital buffer requirement")
            _write_document(store, "doc-scattered", "ir-scattered", "scattered.md", "buffer of working capital")
            registry_store.rebuild_index(store)
            build_collection_index(store)

            phrase = search_collection(store, query='"capital buffer"', limit=10)

            self.assertEqual(phrase["match_mode"], "all_terms")
            self.assertEqual(phrase["result_count"], 1)
            self.assertEqual(phrase["results"][0]["registry_document_id"], "doc-phrase")

    def test_required_query_groups_explain_fts_matches_and_bind_cursor(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / ".documa"
            _write_document(
                store, "doc-exact", "ir-exact", "exact.md", "",
                blocks=[
                    {"id": "via", "title": "Through hole vias in PCB", "body": "The 貫通孔 is plated.", "keywords": ["through via"]},
                    {"id": "other", "body": "PCB layers contain a through hole vias example."},
                    {"id": "partial", "body": "The through hole vias are plated."},
                    {"id": "nonadjacent", "body": "PCB holes go through the board and form vias."},
                ],
            )
            registry_store.rebuild_index(store)
            build_collection_index(store)
            groups = [["through via", "through hole vias", "貫通孔"], ["PCB"]]
            payload = search_collection(store, query_groups=groups)
            self.assertEqual(payload["match_mode"], "all_groups")
            hits = {row["block_id"]: row["matched_groups"] for row in payload["results"]}
            self.assertEqual(hits, {
                "via": [
                    [
                        {"variant": "through via", "fields": ["keywords"]},
                        {"variant": "through hole vias", "fields": ["title", "heading_path"]},
                        {"variant": "貫通孔", "fields": ["preview", "body"]},
                    ],
                    [{"variant": "PCB", "fields": ["title", "heading_path"]}],
                ],
                "other": [
                    [{"variant": "through hole vias", "fields": ["preview", "body"]}],
                    [{"variant": "PCB", "fields": ["preview", "body"]}],
                ],
            })
            filters = {"block_type": ["paragraph"]}
            first = search_collection(store, query_groups=groups, filters=filters, limit=1)
            resumed = search_collection(
                store, query_groups=groups, filters=filters, limit=1, cursor=first["next_cursor"]
            )
            self.assertNotEqual(first["results"][0]["block_id"], resumed["results"][0]["block_id"])
            changed = search_collection(
                store, query_groups=[["PCB"]], filters=filters, cursor=first["next_cursor"],
            )
            self.assertEqual(changed["code"], "SEARCH_CURSOR_INVALID")
            self.assertEqual(search_collection(store, query_groups=[[]])["code"], "QUERY_GROUPS_INVALID")
            self.assertEqual(search_collection(store, query_groups=[["PCB"], ["absent"]])["results"], [])
            nav = call_documa_tool("documa_search_collection", {
                "store_dir": str(store), "query_groups": groups, "group_by_document": True,
            })["structuredContent"]
            self.assertEqual(
                {row["block_id"]: row["matched_groups"] for row in nav["results"][0]["top_refs"]}, hits
            )
            with mock.patch("sys.stdout", new_callable=StringIO) as stdout:
                code = main(["search-collection", "--store-dir", str(store), "--query-groups-json", json.dumps(groups)])
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(stdout.getvalue())["result_count"], 2)

    def test_collection_batch_keeps_question_order_and_deduplicates_read_refs(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / ".documa"
            _write_document(store, "doc-target", "ir-target", "target.md", "capital buffer requirement")
            registry_store.rebuild_index(store)
            build_collection_index(store)
            questions = [
                {"question_id": "A", "query": "capital buffer"},
                {"question_id": "B", "query": "capital unavailable"},
                {"question_id": "C", "query_groups": [["capital", "funds"], ["buffer"]]},
                {"question_id": "D", "query_groups": [[]]},
            ]
            with mock.patch("sys.stdout", new_callable=StringIO) as stdout:
                code = main([
                    "search-collection-batch", "--store-dir", str(store),
                    "--questions-json", json.dumps(questions),
                ])
            self.assertEqual(code, 0)
            payload = json.loads(stdout.getvalue())
            self.assertEqual(
                [(item["question_id"], item["status"]) for item in payload["items"]],
                [("A", "hits"), ("B", "no_hits"), ("C", "hits"), ("D", "error")],
            )
            completed = [item["completed_ms"] for item in payload["items"]]
            self.assertEqual(completed, sorted(completed))
            self.assertLessEqual(completed[-1], payload["elapsed_ms"])
            self.assertEqual(payload["read_refs"], [
                {"ir_path": "doc-target", "store_dir": str(store), "block_ids": ["target-block"]},
            ])

    def test_compact_batch_shares_exact_evidence_and_respects_serialized_budget(self):
        class Counter:
            name = "test:utf8"

            def count(self, text):
                return len(text.encode("utf-8"))

        counter = Counter()
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / ".documa"
            quote = "資本緩衝須計入原幣金額。"
            for name in ("alpha", "beta"):
                _write_document(store, f"doc-{name}", f"ir-{name}", f"{name}.md", quote)
            registry_store.rebuild_index(store)
            build_collection_index(store)
            questions = [
                {"question_id": "A", "query": "資本緩衝"},
                {"question_id": "B", "query": "原幣金額"},
                {"question_id": "C", "query": "missing"},
            ]
            with mock.patch("documa.core.token_counting.get_local_token_counter", return_value=counter):
                with mock.patch("sys.stdout", new_callable=StringIO) as stdout:
                    code = main([
                        "search-collection-batch", "--store-dir", str(store),
                        "--questions-json", json.dumps(questions), "--response-profile", "compact",
                        "--include-evidence", "--max-response-tokens", "8192",
                    ])
                payload = json.loads(stdout.getvalue())
            self.assertEqual(code, 0, payload)
            self.assertEqual([item["status"] for item in payload["items"]], ["hits", "hits", "no_hits"])
            self.assertEqual(payload["items"][0]["refs"], payload["items"][1]["refs"])
            self.assertEqual(len(payload["evidence"]), 2)
            self.assertEqual(payload["quotes"], [{"id": "t1", "text": quote}])
            for ref in payload["evidence"]:
                self.assertEqual(ref["state"], "verified")
                self.assertEqual(ref["span"], [0, len(quote)])
                self.assertEqual(ref["quote_id"], "t1")
            self.assertEqual(payload["budget"]["used"], counter.count(compact_json(payload)))
            self.assertLessEqual(payload["budget"]["used"], 8192)

    def test_compact_batch_continuation_is_bound_to_query_scope_and_generation(self):
        class Counter:
            name = "test:utf8"

            def count(self, text):
                return len(text.encode("utf-8"))

        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / ".documa"
            blocks = [{"id": f"block-{i}", "body": f"calibration window variant {i}."} for i in range(3)]
            _write_document(store, "doc-target", "ir-target", "target.md", "", blocks=blocks)
            registry_store.rebuild_index(store)
            build_collection_index(store)
            args = {
                "store_dir": str(store), "response_profile": "compact", "limit": 1,
                "questions": [{"question_id": "A", "query": "calibration"}],
            }

            def call(**extra):
                return call_documa_tool("documa_search_collection_batch", {**args, **extra})["structuredContent"]

            with mock.patch("documa.core.token_counting.get_local_token_counter", return_value=Counter()):
                one = call()
                self.assertEqual(one["status"], "partial")
                cursor = one["continuation"]["cursor"]
                two = call(cursor=cursor)
                self.assertNotEqual(one["evidence"][0]["block_id"], two["evidence"][0]["block_id"])
                self.assertEqual(call(cursor=cursor, limit=2)["code"], "INVALID_CURSOR")
                corrupt = ("A" if cursor[0] != "A" else "B") + cursor[1:]
                self.assertEqual(call(cursor=corrupt)["code"], "INVALID_CURSOR")
                self.assertEqual(build_collection_index(store)["status"], "ok")
                self.assertEqual(call(cursor=cursor)["code"], "STALE_CURSOR")

    def test_topic_route_expands_across_documents_with_original_evidence(self):
        class Counter:
            name = "test:utf8"

            def count(self, text):
                return len(text.encode("utf-8"))

        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / ".documa"
            main_quote = "Original calibration offset rises below the frost threshold."
            linked = f"{main_quote}\n\n[field measurement](field.md)"
            field_quote = "The offset falls below the frost threshold."
            _write_document(store, "doc-author", "ir-author", "author.md", "", metadata={"author": "Casey"}, blocks=[
                {"id": "author-a", "title": "Calibration offset", "body": linked, "keywords": ["calibration", "offset"]},
                {"id": "author-b", "title": "Dry calibration", "body": "Calibration offset varied under dry conditions.",
                 "keywords": ["calibration", "offset"]},
            ])
            _write_document(store, "doc-copy", "ir-copy", "copy.md", "", blocks=[
                {"id": "copy-a", "body": linked, "keywords": ["calibration", "offset"]},
            ])
            _write_document(store, "doc-field", "ir-field", "field.md", "",
                            metadata={"authors": ["Casey"], "published_at": "2026-01-01"}, blocks=[
                {"id": "field-a", "title": "Offset measurement", "body": field_quote, "keywords": ["offset"]},
            ])
            _write_document(store, "doc-single", "ir-single", "single.md", "", blocks=[
                {"id": "one", "body": "The instrument has one serial number.", "keywords": ["serial"]},
            ])
            registry_store.rebuild_index(store)
            self.assertEqual(build_collection_index(store)["status"], "ok")
            args = {"store_dir": str(store), "response_profile": "compact", "max_response_tokens": 8192, "include_evidence": True}
            questions = [
                {"question_id": "compare", "query": "calibration"},
                {"question_id": "condition", "query_groups": [["calibration"], ["frost"]]},
                {"question_id": "alias", "query": "offset"},
                {"question_id": "copy", "query": "original calibration"},
                {"question_id": "single", "query": "serial"},
                {"question_id": "absent", "query": "unsampled"},
            ]

            def tool(route, **values):
                return call_documa_tool("documa_search_collection_batch", {
                    **args, "questions": questions, "route": route, **values,
                })["structuredContent"]

            with mock.patch("documa.core.token_counting.get_local_token_counter", return_value=Counter()):
                self.assertEqual(tool("topics")["warnings"], [{"code": "TOPIC_INDEX_UNAVAILABLE"}])
            with mock.patch("documa.core.token_counting.get_local_token_counter", side_effect=AssertionError("model counter called")):
                with mock.patch("sys.stdout", new_callable=StringIO) as stdout:
                    code = main(["index-collection", "--store-dir", str(store), "--build-topics"])
                built = json.loads(stdout.getvalue())
            self.assertEqual(code, 0, built)
            self.assertEqual(built["topics"]["state"], "ready")
            self.assertGreater(built["topics"]["references"], 0)

            def sources(response):
                by_ref = {row["id"]: row["document_id"] for row in response["evidence"]}
                return {item["question_id"]: set(by_ref[ref] for ref in item["refs"]) for item in response["items"]}

            with mock.patch("documa.core.token_counting.get_local_token_counter", return_value=Counter()):
                plain = tool("lexical")
                topical = tool("topics")
                scoped = tool("topics", document_ids=["doc-author", "doc-copy"])
                filtered = tool("topics", filters={"page": 2})
                self.assertNotIn("doc-field", sources(plain)["compare"])
                self.assertEqual(sources(topical)["compare"], {"doc-author", "doc-field"})
                self.assertIn("doc-field", sources(topical)["condition"])
                self.assertIn("doc-field", sources(topical)["copy"])
                self.assertEqual(sources(topical)["single"], {"doc-single"})
                self.assertEqual(sources(topical)["absent"], set())
                self.assertNotIn("doc-field", sources(scoped)["compare"])
                self.assertEqual(scoped["items"][0]["coverage"]["candidate_sources"], 1)
                self.assertTrue(all(not values for values in sources(filtered).values()))
                self.assertIn(field_quote, {entry["text"] for entry in topical["quotes"]})
                compare = topical["items"][0]
                self.assertEqual(compare["coverage"]["candidate_sources"], 2)
                self.assertEqual(set(compare["coverage"]["gaps"]), {"duplicate_source_content", "shared_author"})
                self.assertEqual(compare["topics"][0]["witness_count"], 2)
                with mock.patch("sys.stdout", new_callable=StringIO) as stdout:
                    code = main(["delete-document", "doc-field", "--store-dir", str(store), "--yes"])
                removed = json.loads(stdout.getvalue())
                self.assertEqual(code, 0, removed)
                self.assertEqual(removed["index_update"]["status"], "ok", removed)
                after = tool("topics")
                self.assertNotIn("doc-field", sources(after)["compare"])
                self.assertNotIn("warnings", after)
                from documa.interfaces.tools import ingest_document_tool

                replacement = Path(tmp) / "replacement.md"
                replacement.write_text("# Offset\n\nThe offset stays zero in dry conditions.", encoding="utf-8")
                ingested = ingest_document_tool(str(replacement), store_dir=str(store), keyword_provider="ngram")
                self.assertEqual(ingested["status"], "ok", ingested)
                after_ingest = tool("topics")
                self.assertIn(ingested["document_id"], sources(after_ingest)["compare"])
                self.assertNotIn("warnings", after_ingest)
                self.assertEqual(build_collection_index(store, build_topics=False)["topics"]["state"], "disabled")
                self.assertEqual(tool("topics")["warnings"], [{"code": "TOPIC_INDEX_UNAVAILABLE"}])

    def test_cjk_subphrase_queries_match_indexed_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / ".documa"
            _write_document(store, "doc-zh", "ir-zh", "zh.md", "本節說明資本緩衝要求的計算方式。")
            _write_document(store, "doc-zh-other", "ir-zh-other", "zh2.md", "本節討論流動性覆蓋比率。")
            registry_store.rebuild_index(store)
            build_collection_index(store)

            result = search_collection(store, query="資本緩衝", limit=10)

            self.assertEqual(result["match_mode"], "all_terms")
            self.assertEqual(result["result_count"], 1)
            self.assertEqual(result["results"][0]["registry_document_id"], "doc-zh")

    def test_health_reports_outdated_index_version_as_stale(self):
        from documa.collections import sqlite_index

        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / ".documa"
            _write_document(store, "doc-active-a", "ir-a", "alpha.md", "version needle")
            registry_store.rebuild_index(store)
            build_collection_index(store)

            with mock.patch.object(sqlite_index, "INDEX_VERSION", "999"):
                health = store_collection_health(store)

            self.assertEqual(health["status"], "warning")
            self.assertEqual(health["code"], "COLLECTION_INDEX_STALE")
            self.assertTrue(health["index_version_outdated"])

    def test_collection_health_reports_missing_and_stale_indexes(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / ".documa"
            missing = store_collection_health(store)
            self.assertEqual(missing["status"], "warning")
            self.assertEqual(missing["code"], "COLLECTION_INDEX_NOT_FOUND")

            _write_document(store, "doc-active-a", "ir-a", "alpha.md", "alpha needle")
            registry_store.rebuild_index(store)
            build_collection_index(store)
            health = store_collection_health(store)

            self.assertEqual(health["status"], "ok")
            self.assertEqual(health["collection_id"], "default")
            self.assertEqual(health["document_count"], 1)
            self.assertEqual(health["block_count"], 1)


    def test_registry_changes_mark_index_stale_and_filter_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / ".documa"
            _write_document(store, "doc-active-a", "ir-a", "alpha.md", "stale needle")
            registry_store.rebuild_index(store)
            build_collection_index(store)

            registry_path = store / "registry.json"
            registry = json.loads(registry_path.read_text(encoding="utf-8"))
            registry["documents"][0]["status"] = "superseded"
            registry_path.write_text(json.dumps(registry, ensure_ascii=False), encoding="utf-8")

            searched = search_collection(store, query="stale")
            health = store_collection_health(store)

            self.assertEqual(searched["status"], "ok")
            self.assertEqual(searched["result_count"], 0)
            self.assertEqual(health["status"], "warning")
            self.assertEqual(health["code"], "COLLECTION_INDEX_STALE")
            self.assertEqual(health["stale_documents"], ["doc-active-a"])

    def test_tool_and_cli_surfaces_expose_collection_search(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / ".documa"
            _write_document(store, "doc-active-a", "ir-a", "alpha.md", "tooling collection needle")
            registry_store.rebuild_index(store)

            indexed = call_documa_tool("documa_index_collection", {"store_dir": str(store)})
            searched = call_documa_tool("documa_search_collection", {"store_dir": str(store), "query": "tooling"})
            schemas = {tool["name"] for tool in list_documa_tools()}

            self.assertFalse(indexed["isError"])
            self.assertFalse(searched["isError"])
            self.assertIn("documa_index_collection", schemas)
            self.assertIn("documa_search_collection", schemas)
            self.assertEqual(searched["structuredContent"]["results"][0]["document_id"], "doc-active-a")

            old_stdout = sys.stdout
            sys.stdout = StringIO()
            try:
                index_exit_code = main(["index-collection", "--store-dir", str(store)])
                index_output = json.loads(sys.stdout.getvalue())
            finally:
                sys.stdout = old_stdout

            self.assertEqual(index_exit_code, 0)
            self.assertEqual(index_output["status"], "ok")
            self.assertEqual(index_output["block_count"], 1)

            old_stdout = sys.stdout
            sys.stdout = StringIO()
            try:
                search_exit_code = main(["search-collection", "--store-dir", str(store), "--query", "tooling"])
                search_output = json.loads(sys.stdout.getvalue())
            finally:
                sys.stdout = old_stdout

            self.assertEqual(search_exit_code, 0)
            self.assertEqual(search_output["status"], "ok")
            self.assertEqual(search_output["result_count"], 1)

    def test_doctor_reports_collection_health_when_store_dir_is_provided(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / ".documa"
            _write_document(store, "doc-active-a", "ir-a", "alpha.md", "doctor collection needle")
            registry_store.rebuild_index(store)
            build_collection_index(store)

            payload = call_documa_tool(
                "documa_doctor",
                {"project_root": ".", "include_benchmark": False, "store_dir": str(store)},
            )["structuredContent"]

            self.assertIn("collection_health", payload)
            self.assertEqual(payload["collection_health"]["status"], "ok")
            self.assertEqual(payload["collection_health"]["block_count"], 1)


if __name__ == "__main__":
    unittest.main()
