"""Compare lexical and local-vector search against frozen bilingual excerpts."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import tempfile
from pathlib import Path
from time import perf_counter

from documa.collections.sqlite_index import build_collection_index
from documa.core.ir import (
    BlockIR, BlockType, DocumentBlockIR, DocumentBlockType, DocumentIR, PageIR, TextContent,
)
from documa.interfaces.tools import read_block_tool, search_collection_tool, verify_citation_fragments_tool
from documa.search.e5 import E5Encoder
from documa.collections.local_vectors import ExactVectorRetriever
from documa.search.retrievers import register_retriever, unregister_retriever
from documa.storage.payloads import write_payload


FIXTURE = Path(__file__).parent / "collection_fixtures" / "semantic-e5.json"
NAME = "benchmark-local-e5"


def _require(response: dict) -> dict:
    if response["status"] != "ok":
        raise RuntimeError(response)
    return response


def build_fixture(store: Path, facts: list[dict]) -> list[tuple[str, str, str, str, str]]:
    entries = []
    queries = []
    for number, fact in enumerate(facts):
        for locale, lang in (("en", "en"), ("zh", "zh-Hant")):
            identifier = f"doc-{fact['id']}-{locale}"
            directory = store / "documents" / identifier
            directory.mkdir(parents=True, exist_ok=True)
            text = fact[locale]
            block = BlockIR(id="original", type=BlockType.PARAGRAPH, page_number=1, text=TextContent(text))
            document = DocumentIR(
                id=f"ir-{fact['id']}-{locale}", source_name=f"{fact['id']}-{locale}.md", parser="markdown",
                pages=[PageIR(id="p1", page_number=1, width=0, height=0, blocks=[block])],
                document_blocks=[DocumentBlockIR(
                    id="answer", type=DocumentBlockType.PARAGRAPH, source_block_ids=[block.id],
                    page_refs=[1], order_index=1,
                )], metadata={"languages": [lang]},
            )
            ir_path = directory / "documa.ir.json"
            write_payload(ir_path, document)
            entries.append({
                "document_id": identifier, "ir_document_id": document.id, "source_name": document.source_name,
                "ir_path": ir_path.relative_to(store).as_posix(), "status": "active",
                "content_hash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            })
            queries.append((locale, fact[f"{locale}_query"], identifier, lang, text))
            if number % 2 == (0 if locale == "en" else 1):
                queries.append(("cross", fact["cross_query"], identifier, lang, text))
    write_payload(store / "registry.json", {"registry_version": "1", "documents": entries})
    _require(build_collection_index(store))
    return queries


def _verify(store: Path, document: str, block: str, quote: str) -> bool:
    scope = {"store_path" if store.is_file() else "store_dir": str(store)}
    result = _require(verify_citation_fragments_tool(
        document, [{"block_id": block, "kind": "text", "quote": quote}], **scope,
    ))
    return result["items"][0]["state"] == "verified"


def trial(store: Path, case: tuple, retriever: str | None) -> dict:
    group, query, expected, lang, gold = case
    scope = {"store_path" if store.is_file() else "store_dir": str(store)}
    start = perf_counter()
    result = _require(search_collection_tool(
        query, limit=10, filters={"language": [lang]},
        retriever=retriever, max_response_tokens=0, **scope,
    ))
    search_ms = (perf_counter() - start) * 1000
    first_ms = None
    for hit in result["results"]:
        read = _require(read_block_tool(hit["document_id"], hit["block_id"], max_chars=200, **scope))
        if _verify(store, hit["document_id"], hit["block_id"], read["content"]):
            first_ms = (perf_counter() - start) * 1000
            break
    gold_hit = next((hit for hit in result["results"] if hit["document_id"] == expected), None)
    verified = gold_hit is not None and _verify(store, expected, gold_hit["block_id"], gold)
    return {
        "group": group, "gold_id": expected, "verified": verified, "search_ms": search_ms,
        "first_evidence_ms": first_ms, "hits": len(result["results"]),
        "retrieval": result.get("retrieval"),
    }


def _p95(values: list[float]) -> float:
    return sorted(values)[math.ceil(len(values) * 0.95) - 1]


def main() -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--model", type=Path, required=True)
    cli.add_argument("--tokenizer", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--samples", type=int, default=2)
    cli.add_argument("--packed", action="store_true")
    args = cli.parse_args()
    if args.samples < 1:
        cli.error("Expected positive --samples")
    raw = FIXTURE.read_bytes()
    facts = json.loads(raw)
    encoder = E5Encoder(args.model, args.tokenizer)
    with tempfile.TemporaryDirectory(prefix="documa-semantic-replay-") as directory:
        store = Path(directory) / "legacy"
        store.mkdir()
        cases = build_fixture(store, facts)
        if args.packed:
            from documa.collections.collection_store import pack_collection

            target = Path(directory) / "collection.sqlite3"
            _require(pack_collection(store, target))
            store = target
        retriever = ExactVectorRetriever(store, encoder)
        built = retriever.build()
        register_retriever(NAME, retriever, external=False)
        pairs = []
        try:
            for case in cases[:3]:
                trial(store, case, None)
                trial(store, case, NAME)
            for sample in range(args.samples):
                for number, case in enumerate(cases):
                    modes = (None, NAME) if (sample + number) % 2 == 0 else (NAME, None)
                    observations = {mode: trial(store, case, mode) for mode in modes}
                    pairs.append({"lexical": observations[None], "hybrid": observations[NAME]})
        finally:
            unregister_retriever(NAME)
            if args.packed:
                from documa.collections.collection_store import CollectionStore

                CollectionStore(store, read_only=True).close()
    summary = {}
    comparable = [pair for pair in pairs if all(item["first_evidence_ms"] is not None for item in pair.values())]
    for mode in ("lexical", "hybrid"):
        summary[mode] = {
            group: sum(pair[mode]["verified"] for pair in pairs if pair[mode]["group"] == group)
            / sum(pair[mode]["group"] == group for pair in pairs)
            for group in ("en", "zh", "cross")
        }
        summary[mode]["macro_recall"] = sum(pair[mode]["verified"] for pair in pairs) / len(pairs)
        summary[mode]["search_p95_ms"] = _p95([pair[mode]["search_ms"] for pair in pairs])
        summary[mode]["paired_first_evidence_p95_ms"] = _p95(
            [pair[mode]["first_evidence_ms"] for pair in comparable]
        ) if comparable else None
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({
        "model": built, "fixture_sha256": hashlib.sha256(raw).hexdigest(), "questions": len(cases),
        "comparable_first_evidence_pairs": len(comparable), "summary": summary, "pairs": pairs,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
