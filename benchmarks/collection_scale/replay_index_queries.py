"""Replay the same lexical contracts and timings before and after index changes."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
import json
import math
from pathlib import Path
import platform
import sqlite3
import subprocess
import sys
from time import perf_counter

from documa.collections import sqlite_index
from documa.core.search_filters import parse_search_filters
from documa.interfaces import tools


CASES = {
    "collection-top": ("collection", {"query": "pcb"}),
    "collection-wide-filter": ("collection", {"query": "pcb", "filters": {"page": {"min": 1, "max": 500}}}),
    "collection-narrow-filter": ("collection", {"query": "pcb", "filters": {"page": {"min": 4, "max": 4}}}),
    "collection-low": ("collection", {"query": "dielectric"}),
    "collection-group": ("collection", {"query": "pcb", "group_by_document": True}),
    "collection-phrase": ("collection", {"query_groups": [["relative permittivity"], ["dielectric"]]}),
    "collection-offset": ("collection", {"query": "pcb", "offset": 10}),
    "document-top": ("document", {"query": "pcb"}),
    "document-wide-filter": ("document", {"query": "pcb", "filters": {"page": {"min": 1, "max": 500}}}),
}
EVIDENCE_CASES = {"collection-wide-filter", "document-wide-filter"}


def _digest(value: object) -> str:
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def _checked(response: dict) -> dict:
    if response["status"] != "ok":
        raise RuntimeError(response)
    return response


def _trial(case: str, store: Path, ir: Path) -> dict:
    kind, options = CASES[case]
    start = perf_counter()
    if kind == "collection":
        payload = _checked(tools.search_collection_tool(store_dir=str(store), limit=10, **options))
    else:
        payload = _checked(tools.search_blocks_tool(ir_path=str(ir), limit=10, **options))
    candidate_ms = (perf_counter() - start) * 1000
    first_evidence_ms = None
    if case in EVIDENCE_CASES:
        for hit in payload["results"]:
            doc_ref = hit["document_id"] if kind == "collection" else str(ir)
            block_id = hit["block_id"]
            read = _checked(tools.read_block_tool(doc_ref, block_id, store_dir=str(store), max_chars=200))
            quote = read.get("content", "")[:80].strip()
            if not quote:
                continue
            verified = _checked(tools.verify_citation_fragments_tool(
                doc_ref, [{"block_id": block_id, "kind": "text", "quote": quote}], store_dir=str(store)
            ))
            if verified["items"][0]["state"] == "verified":
                json.dumps(verified, ensure_ascii=False)
                first_evidence_ms = (perf_counter() - start) * 1000
                break
        if first_evidence_ms is None:
            raise RuntimeError(f"{case} did not yield a verified excerpt")
    payload.pop("next_cursor", None)
    return {
        "search_ms": candidate_ms,
        "first_evidence_ms": first_evidence_ms,
        "shape_sha256": _digest(payload),
        "returned": len(payload["results"]),
    }


def _metrics(runs: list[dict]) -> dict:
    fingerprints = {item["shape_sha256"] for item in runs}
    if len(fingerprints) != 1:
        raise RuntimeError(f"Unstable result contract over {len(runs)} runs")
    info = {"contract_sha256": fingerprints.pop(), "returned": runs[0]["returned"]}
    for field in ("search_ms", "first_evidence_ms"):
        samples = sorted(item[field] for item in runs if item[field] is not None)
        if samples:
            info[field] = {
                "p50": samples[math.ceil(0.50 * len(samples)) - 1],
                "p95": samples[math.ceil(0.95 * len(samples)) - 1],
                "samples": [item[field] for item in runs],
            }
    return info


def _index_diagnostics(store: Path) -> dict:
    uri = sqlite_index.index_path(store).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        predicate = parse_search_filters(CASES["collection-wide-filter"][1]["filters"])
        where, params = sqlite_index._filter_sql(predicate)
        match, _ = sqlite_index._fts_query_variants("pcb")
        sql = sqlite_index._match_sql(0, where, rank_by_document=False)
        arguments = (match, sqlite_index.DEFAULT_COLLECTION_ID, *params, -1)
        return {
            "collections": conn.execute("SELECT collection_id, index_version FROM collections").fetchall(),
            "documents": conn.execute("SELECT count(*) FROM documents").fetchone()[0],
            "blocks": conn.execute("SELECT count(*) FROM blocks").fetchone()[0],
            "wide_filter_pre_dedup_matches": sum(1 for _ in conn.execute(sql, arguments)),
            "wide_filter_match_plan": [row[-1] for row in conn.execute("EXPLAIN QUERY PLAN " + sql, arguments)],
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, required=True)
    parser.add_argument("--ir", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--samples", type=int, default=100)
    parser.add_argument("--cold-samples", type=int, default=3)
    parser.add_argument("--concurrency", type=int, choices=(1, 4), default=1)
    parser.add_argument("--case", action="append", choices=CASES)
    parser.add_argument("--worker", choices=CASES, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(_trial(args.worker, args.store, args.ir)))
        return 0
    if args.output is None or args.samples < 1 or args.cold_samples < 0:
        parser.error("Expected --output, positive --samples and nonnegative --cold-samples")
    cases = args.case or list(CASES)
    report = {
        "ref": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "working_tree": subprocess.check_output(["git", "status", "--porcelain"], text=True).splitlines(),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "registry_sha256": sha256((args.store / "registry.json").read_bytes()).hexdigest(),
        "ir_sha256": sha256(args.ir.read_bytes()).hexdigest(),
        "ir_bytes": args.ir.stat().st_size,
        "concurrency": args.concurrency,
        "query_cases": {name: CASES[name] for name in cases},
        "timing_boundary": "in-process search tool wall time, with separate first-verified-evidence timing",
        "cold_boundary": "fresh Python process; OS filesystem cache not cleared",
        "index_diagnostics": _index_diagnostics(args.store),
        "cases": {},
    }
    for name in cases:
        for _ in range(3):
            _trial(name, args.store, args.ir)
        if args.concurrency == 1:
            warm = [_trial(name, args.store, args.ir) for _ in range(args.samples)]
        else:
            with ThreadPoolExecutor(max_workers=args.concurrency) as executor:
                warm = list(executor.map(lambda _: _trial(name, args.store, args.ir), range(args.samples)))
        cold = [
            json.loads(subprocess.check_output(
                [sys.executable, "-B", __file__, "--store", str(args.store), "--ir", str(args.ir), "--worker", name]
            ))
            for _ in range(args.cold_samples)
        ]
        stats = _metrics(warm)
        report["cases"][name] = {"warm": stats, "cold": _metrics(cold) if cold else None}
        print(f"{name}: {stats['search_ms']['p95']:.2f} ms p95", flush=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
