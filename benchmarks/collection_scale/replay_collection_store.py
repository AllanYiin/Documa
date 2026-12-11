"""Time Collection I/O against a frozen long-document candidate workload."""

from __future__ import annotations

import argparse
import json
import math
import os
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import local
from time import perf_counter

from documa.collections import sqlite_index
from documa.interfaces.tools import read_block_tool, search_collection_tool, verify_citation_fragments_tool
from documa.search.retrievers import RetrievalCandidate, register_retriever, unregister_retriever


def _p95(values: list[float]) -> float:
    return sorted(values)[math.ceil(len(values) * 0.95) - 1]


def workload(root: Path) -> tuple[str, list[tuple[str, str, str]]]:
    registry = json.loads((root / "registry.json").read_bytes())
    entries = sorted(registry["documents"], key=lambda entry: (root / entry["ir_path"]).stat().st_size, reverse=True)
    with closing(sqlite3.connect(sqlite_index.index_path(root))) as conn:
        for entry in entries:
            identifier = entry["document_id"]
            rows = conn.execute(
                """
                SELECT registry_document_id, block_id, ir_document_id FROM blocks
                WHERE registry_document_id=? AND block_type='paragraph' AND length(body)>100
                ORDER BY order_index LIMIT 30
                """,
                (identifier,),
            ).fetchall()
            if len(rows) == 30:
                return identifier, rows
    raise ValueError("No long-document candidate fixture is available")


def replay(root: Path, count: int, *, packed: Path | None = None, concurrency: int = 1, warmups: int = 3) -> dict:
    document, candidates = workload(root)

    class FixtureRetriever:
        def retrieve(self, request):
            return (RetrievalCandidate(doc, block, request.generation, source) for doc, block, source in candidates)

    register_retriever("collection-store-benchmark", FixtureRetriever(), external=False)
    settings = {"store_dir": str(root)} if packed is None else {"store_path": str(packed)}
    recording = local()

    def audit(event, args):
        if not getattr(recording, "enabled", False):
            return
        if event == "open" and isinstance(args[0], (str, bytes, os.PathLike)):
            name = os.fsdecode(args[0])
            if name.endswith((".json", ".idx")):
                recording.opens.append(name)
        if event == "documa.collection.decode":
            recording.decoded.append(args[0])

    sys.addaudithook(audit)

    def trial(mode):
        recording.opens, recording.decoded = [], []
        recording.enabled = True
        try:
            start = perf_counter()
            query = search_collection_tool(
                "pcb", document_ids=[document], limit=5, max_response_tokens=0,
                retriever="collection-store-benchmark" if mode == "hybrid" else None, **settings,
            )
            candidate_ms = (perf_counter() - start) * 1000
            for hit in query["results"]:
                read = read_block_tool(hit["document_id"], hit["block_id"], max_chars=160, **settings)
                quote = read.get("content", "")[:80].strip()
                if not quote:
                    continue
                verified = verify_citation_fragments_tool(
                    hit["document_id"], [{"block_id": hit["block_id"], "kind": "text", "quote": quote}],
                    **settings,
                )
                if verified["items"][0]["state"] == "verified":
                    break
            else:
                raise RuntimeError(f"{mode} produced no verifiable evidence")
            elapsed_ms = (perf_counter() - start) * 1000
        finally:
            recording.enabled = False
        return {
            "candidate_ms": candidate_ms, "first_evidence_ms": elapsed_ms,
            "legacy_file_opens": len(recording.opens),
            "legacy_ir_bytes": sum(Path(p).stat().st_size for p in recording.opens if p.endswith("documa.ir.json")),
            "packed_fragment_bytes": sum(recording.decoded),
        }

    report = {}
    try:
        for mode in ("lexical", "hybrid"):
            for _ in range(warmups):
                trial(mode)
            if concurrency == 1:
                samples = [trial(mode) for _ in range(count)]
            else:
                with ThreadPoolExecutor(max_workers=concurrency) as executor:
                    samples = list(executor.map(trial, [mode] * count))
            report[mode] = {key: _p95([sample[key] for sample in samples]) for key in samples[0]}
            report[mode]["samples"] = samples
    finally:
        unregister_retriever("collection-store-benchmark")
    try:
        import psutil

        memory = psutil.Process().memory_info()
        peak_memory = getattr(memory, "peak_wset", None)
    except ImportError:
        peak_memory = None
    if sys.platform == "linux":
        import resource

        peak_memory = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
    return {"document_id": document, "count": count, "concurrency": concurrency, "warmups": warmups,
            "peak_rss_bytes": peak_memory, "modes": report}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, required=True)
    parser.add_argument("--packed", type=Path)
    parser.add_argument("--samples", type=int, default=100)
    parser.add_argument("--warmups", type=int, default=3)
    parser.add_argument("--concurrency", type=int, choices=(1, 4), default=1)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.samples < 1 or args.warmups < 0:
        parser.error("Expected positive --samples and nonnegative --warmups")
    result = replay(args.store.resolve(), args.samples, packed=args.packed,
                    concurrency=args.concurrency, warmups=args.warmups)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print({mode: {k: v for k, v in value.items() if k != "samples"} for mode, value in result["modes"].items()})
