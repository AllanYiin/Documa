"""Measure exact local search over seeded vector snapshots at several scales."""

from __future__ import annotations

import argparse
from contextlib import closing
import json
import math
from pathlib import Path
import platform
import sqlite3
import tempfile
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter

from documa.core.search_filters import SearchFilters
from documa.search.e5 import E5Encoder
from documa.collections.local_vectors import ExactVectorRetriever, _DB_NAME, _initialize_vector_store
from documa.search.retrievers import RetrievalRequest

QUERIES = (
    "capacity decay in cold environments",
    "過厚導體造成的影響",
    "fuel use under heavy loads",
    "膨脹時要留多少空間",
    "cross-language evidence search",
)


def _seed(path: Path, size: int, encoder: E5Encoder) -> None:
    import numpy as np

    rng = np.random.default_rng(42017)
    with closing(sqlite3.connect(path)) as conn:
        _initialize_vector_store(conn)
        with conn:
            conn.execute("INSERT INTO vector_snapshots VALUES ('default', ?, 'seed', ?)",
                         (encoder.signature, encoder.dimensions))
            for start in range(0, size, 512):
                stop = min(start + 512, size)
                matrix = rng.standard_normal((stop - start, encoder.dimensions), dtype=np.float32)
                matrix /= np.linalg.norm(matrix, axis=1, keepdims=True)
                rows = []
                for number, vector in enumerate(matrix, start):
                    filters = json.dumps({
                        "pages": [number % 100 + 1], "block_type": "paragraph", "doc_region": "body",
                        "confidence": (number * 7919 % size) / size, "languages": ["en"], "ocr": False,
                    }, separators=(",", ":"))
                    rows.append((
                        "default", encoder.signature, f"doc-{number:09}", "body", 0,
                        f"source-{number:09}", str(number), filters, vector.astype("<f4").tobytes(),
                    ))
                conn.executemany("INSERT INTO vector_blocks VALUES (?,?,?,?,?,?,?,?,?)", rows)


def _p95(values: list[float]) -> float:
    return sorted(values)[math.ceil(len(values) * 0.95) - 1]


def _hnsw(matrix):
    import faiss

    faiss.omp_set_num_threads(2)
    index = faiss.IndexHNSWFlat(matrix.shape[1], 24, faiss.METRIC_INNER_PRODUCT)
    index.hnsw.efConstruction = 96
    index.add(matrix)
    return index


def _ann_candidates(index, query, indices):
    import faiss
    import numpy as np

    parameters = faiss.SearchParametersHNSW()
    parameters.efSearch = 192
    selector = None
    if indices is not None:
        selector = faiss.IDSelectorBatch(np.asarray(indices, dtype=np.int64))
        parameters.sel = selector
    _, result = index.search(query.reshape(1, -1), 10, params=parameters)
    return {int(value) for value in result[0] if value >= 0}


def benchmark(
    root: Path, size: int, encoder: E5Encoder, samples: int, *, compare_ann: bool, concurrency: int,
) -> dict:
    import psutil

    store = root / str(size)
    store.mkdir()
    path = store / _DB_NAME
    started = perf_counter()
    _seed(path, size, encoder)
    seed_ms = (perf_counter() - started) * 1000
    provider = ExactVectorRetriever(store, encoder)
    process = psutil.Process()
    before = process.memory_info().rss
    result = {"blocks": size, "size_bytes": path.stat().st_size, "seed_ms": seed_ms, "shapes": {}}
    index = None
    if compare_ann:
        snapshot = provider._snapshot("default", "seed")
        before_hnsw = perf_counter()
        index = _hnsw(snapshot.matrix)
        result["ann"] = {"build_ms": (perf_counter() - before_hnsw) * 1000, "M": 24, "ef": 192}
    for passing in (None, 0.01, 0.10, 0.50, 0.90):
        filt = SearchFilters(min_confidence=1.0 - passing) if passing else None
        key = "all" if passing is None else str(passing)
        times = []
        ann_times = []
        recall = []
        def observe(sample):
            request = RetrievalRequest(QUERIES[sample % len(QUERIES)], "default", "seed", (), limit=10)
            started = perf_counter()
            actual = list(provider.retrieve_filtered(request, filt))
            elapsed = (perf_counter() - started) * 1000
            if len(actual) != 10 or any(item.generation != "seed" for item in actual):
                raise RuntimeError("The vector benchmark returned an invalid result page")
            if index is not None:
                started = perf_counter()
                indices = snapshot.eligible((), filt)
                approximate = _ann_candidates(index, encoder.encode_query(request.query), indices)
                approximate_ms = (perf_counter() - started) * 1000
                expected = {int(item.document_id.removeprefix("doc-")) for item in actual}
                return elapsed, approximate_ms, len(approximate & expected) / len(expected)
            return elapsed, None, None

        for warmup in range(3):
            observe(warmup)
        if concurrency == 1:
            observations = [observe(sample) for sample in range(samples)]
        else:
            with ThreadPoolExecutor(max_workers=concurrency) as pool:
                observations = list(pool.map(observe, range(samples)))
        for elapsed, approximate_ms, accuracy in observations:
            times.append(elapsed)
            if approximate_ms is not None:
                ann_times.append(approximate_ms)
                recall.append(accuracy)
        result["shapes"][key] = {"p95_ms": _p95(times), "samples_ms": times}
        if ann_times:
            result["shapes"][key].update(
                ann_p95_ms=_p95(ann_times), ann_samples_ms=ann_times, ann_recall_at_10=sum(recall) / len(recall),
            )
    result["resident_increase_bytes"] = max(0, process.memory_info().rss - before)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--tokenizer", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--sizes", type=int, nargs="+", default=[10_000, 100_000])
    parser.add_argument("--samples", type=int, default=100)
    parser.add_argument("--compare-ann", action="store_true", help="Compare with an installed Faiss HNSW")
    parser.add_argument("--concurrency", type=int, choices=(1, 4), default=1)
    args = parser.parse_args()
    if args.samples < 1 or any(size < 1000 for size in args.sizes):
        parser.error("Expected positive --samples and sizes of at least 1000")
    encoder = E5Encoder(args.model, args.tokenizer)
    results = []
    with tempfile.TemporaryDirectory(prefix="documa-vector-scale-") as directory:
        for size in args.sizes:
            report = benchmark(
                Path(directory), size, encoder, args.samples,
                compare_ann=args.compare_ann, concurrency=args.concurrency,
            )
            results.append(report)
            print(size, {key: round(value["p95_ms"], 2) for key, value in report["shapes"].items()}, flush=True)
            if args.compare_ann:
                print("ANN", {key: (round(value["ann_p95_ms"], 2), value["ann_recall_at_10"])
                              for key, value in report["shapes"].items()}, flush=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({
        "model": encoder.signature, "dimensions": encoder.dimensions,
        "method": "seeded corpus vectors, actual E5 query encoding and scoped candidate ranking",
        "platform": platform.platform(), "sqlite": sqlite3.sqlite_version, "concurrency": args.concurrency,
        "tiers": results,
    }, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
