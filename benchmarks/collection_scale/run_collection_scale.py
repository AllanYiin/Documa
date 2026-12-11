"""Repeatable collection indexing, retrieval, and incremental update measurements."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import random
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from documa.collections.sqlite_index import (
    build_collection_index,
    index_path,
    remove_document_index,
    search_collection,
    upsert_document_index,
)
from documa.core.version import __version__
from documa.core.ir import (
    BlockIR,
    BlockType,
    Confidence,
    DocumentBlockIR,
    DocumentBlockType,
    DocumentIR,
    PageIR,
    TextContent,
)
from documa.search.sidecar import build_search_sidecar
from documa.storage.payloads import write_payload


FIXTURE_VERSION = 1
SEED = 42017
TEMPLATES = 256
QUERIES = tuple(
    f"probe{index:02}" if index % 2 else f"測試{index:02}" for index in range(30)
)


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _template(store: Path, template: int) -> tuple[str, int]:
    group = template % len(QUERIES)
    language = "en" if group % 2 else "zh-Hant"
    shared = (
        "analysis comparison system evidence "
        if language == "en"
        else "規格單位比較來源證據 "
    )
    body = f"{QUERIES[group]} {shared * 2} v{template:03}."
    block = BlockIR(
        id=f"raw-{template}",
        type=BlockType.PARAGRAPH,
        page_number=1,
        text=TextContent(body),
        confidence=Confidence.HIGH,
        metadata={"origin": "native"},
    )
    metadata = DocumentBlockIR(
        id=f"block-{template}",
        type=DocumentBlockType.PARAGRAPH,
        source_block_ids=[block.id],
        page_refs=[1],
        content_hash=_sha256(body),
        order_index=1,
    )
    ir = DocumentIR(
        id=f"fixture-{template}",
        source_name=f"fixture-{template}.md",
        parser="markdown",
        pages=[
            PageIR(
                id=f"p-{template}", page_number=1, width=450, height=630, blocks=[block]
            )
        ],
        document_blocks=[metadata],
        metadata={"languages": [language]},
    )
    logical_path = Path("templates") / str(template) / "documa.ir.json"
    write_payload(store / logical_path, ir)
    build_search_sidecar(ir, (store / logical_path).with_name("documa.search.idx"))
    return logical_path.as_posix(), len(body.encode("utf-8"))


def _entry(ordinal: int, template: int, path: str, revision: int = 0) -> dict:
    ident = f"doc-scale-{ordinal:07}"
    return {
        "document_id": ident,
        "ir_document_id": f"fixture-{template}",
        "source_name": f"scale/{ordinal:07}.md",
        "source_path": f"scale/{ordinal:07}.md",
        "content_hash": _sha256(f"{ordinal}:{template}:{revision}"),
        "ir_path": path,
        "status": "active",
    }


def _registry(store: Path, entries: dict[str, dict]) -> None:
    write_payload(
        store / "registry.json",
        {
            "registry_version": "1",
            "documents": sorted(entries.values(), key=lambda row: row["document_id"]),
        },
    )


def _percentile(values: list[float], quantile: float) -> float:
    ordered = sorted(values)
    return ordered[math.ceil(len(ordered) * quantile) - 1]


def _search(store: Path, query: str) -> dict:
    result = search_collection(store, query=query, limit=12)
    if result["status"] != "ok":
        raise RuntimeError(result)
    return result


def _peak_rss() -> int | None:
    if sys.platform == "win32":
        try:
            import psutil
        except ImportError:
            return None
        return psutil.Process().memory_info().peak_wset
    import resource

    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return rss if sys.platform == "darwin" else rss * 1024


def _database_bytes(store: Path) -> int:
    db = index_path(store)
    return sum(
        path.stat().st_size
        for path in (db, db.with_name(db.name + "-wal"), db.with_name(db.name + "-shm"))
        if path.is_file()
    )


def _elapsed(start: float) -> float:
    return round(time.perf_counter() - start, 6)


def benchmark(count: int, root: Path) -> dict:
    rng = random.Random(SEED)
    start = time.perf_counter()
    store = root / "run"
    clean = root / "clean"
    templates = [_template(store, index) for index in range(TEMPLATES)]
    choices = list(range(TEMPLATES))
    rng.shuffle(choices)
    selected = [choices[index % TEMPLATES] for index in range(count)]
    entries = {}
    for index, template in enumerate(selected):
        entry = _entry(index, template, templates[template][0])
        entries[entry["document_id"]] = entry
    _registry(store, entries)
    generation_seconds = _elapsed(start)
    cold = time.perf_counter()
    indexed = build_collection_index(store)
    if indexed["status"] != "ok" or indexed["document_count"] != count:
        raise RuntimeError(indexed)
    ingest_seconds = _elapsed(cold)
    initial_bytes = _database_bytes(store)
    latencies: dict[str, list[float]] = {query: [] for query in QUERIES}
    for query in QUERIES:
        _search(store, query)
    for _ in range(5):
        order = list(QUERIES)
        rng.shuffle(order)
        for query in order:
            request = time.perf_counter()
            _search(store, query)
            latencies[query].append((time.perf_counter() - request) * 1000)
    samples = [sample for measurements in latencies.values() for sample in measurements]

    changed_count = max(1, count // 100)
    picks = rng.sample(range(count), changed_count * 2)
    removed = [f"doc-scale-{value:07}" for value in picks[:changed_count]]
    updated = []
    for value in picks[changed_count:]:
        candidate = (selected[value] + 1) % TEMPLATES
        updated.append(_entry(value, candidate, templates[candidate][0], revision=1))
    added = [
        _entry(count + index, candidate, templates[candidate][0])
        for index, candidate in enumerate(
            rng.randrange(TEMPLATES) for _ in range(changed_count)
        )
    ]
    start_update = time.perf_counter()
    for identity in removed:
        del entries[identity]
    for entry in (*updated, *added):
        entries[entry["document_id"]] = entry
    _registry(store, entries)
    registry_seconds = _elapsed(start_update)
    changes = {}
    for label, group in (("added", added), ("updated", updated), ("removed", removed)):
        started = time.perf_counter()
        successes = 0
        for item in group:
            result = (
                remove_document_index(store, item)
                if label == "removed"
                else upsert_document_index(store, item)
            )
            if result["status"] != "ok":
                raise RuntimeError(result)
            successes += 1
        changes[label] = {"count": successes, "seconds": _elapsed(started)}

    sample_queries = rng.sample(list(QUERIES), 10)
    incremental = {term: _search(store, term) for term in sample_queries}
    clean.mkdir()
    shutil.copytree(store / "templates", clean / "templates", copy_function=shutil.copyfile)
    _registry(clean, entries)
    clean_time = time.perf_counter()
    rebuilt = build_collection_index(clean)
    rebuild_seconds = _elapsed(clean_time)
    if rebuilt["status"] != "ok" or rebuilt["document_count"] != count:
        raise RuntimeError(rebuilt)
    for term in sample_queries:
        if incremental[term] != _search(clean, term):
            raise RuntimeError(
                f"Incremental and clean collection outputs diverged for {term!r}."
            )

    sidecars = sum(
        path.stat().st_size for path in (store / "templates").rglob("*.search.idx")
    )
    return {
        "fixture_version": FIXTURE_VERSION,
        "seed": SEED,
        "documents": count,
        "ir_templates": TEMPLATES,
        "pdf_parser_included": False,
        "chinese_documents": sum(
            template % len(QUERIES) % 2 == 0 for template in selected
        ),
        "english_documents": sum(
            template % len(QUERIES) % 2 == 1 for template in selected
        ),
        "repeated_body_fraction": (count - len(set(selected))) / count,
        "body_utf8_bytes": {
            "min": min(size for _, size in templates),
            "max": max(size for _, size in templates),
        },
        "generation_seconds": generation_seconds,
        "cold_collection_ingest_seconds": ingest_seconds,
        "ingest_docs_per_second": round(count / ingest_seconds, 3),
        "database_bytes": initial_bytes,
        "sidecar_bytes": sidecars,
        "query_count": len(QUERIES),
        "repetitions": 5,
        "p50_ms": round(statistics.median(samples), 6),
        "p95_ms": round(_percentile(samples, 0.95), 6),
        "latencies_ms": latencies,
        "registry_update_seconds": registry_seconds,
        "incremental": changes,
        "rebuild_seconds": rebuild_seconds,
        "incremental_matches_rebuild_queries": sample_queries,
        "result_documents": rebuilt["document_count"],
        "peak_rss_bytes": _peak_rss(),
    }


def _cpu_model() -> str:
    if sys.platform.startswith("linux"):
        try:
            for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
                if line.startswith("model name"):
                    return line.partition(":")[2].strip()
        except OSError:
            pass
    return platform.processor() or platform.machine()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", type=int, nargs="+", default=[1000, 10000, 100000])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--workspace", type=Path, help="Parent for disposable benchmark directories"
    )
    parser.add_argument("--worker", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if any(size < 10 for size in args.sizes):
        parser.error("Collection sizes must each be at least 10.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if args.workspace:
        args.workspace.mkdir(parents=True, exist_ok=True)
    if args.worker:
        with tempfile.TemporaryDirectory(
            prefix=f"documa-scale-{args.worker}-", dir=args.workspace
        ) as directory:
            results = benchmark(args.worker, Path(directory))
        write_payload(args.output, results)
        return

    commit = (
        subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=False
        ).stdout.strip()
        or None
    )
    state = subprocess.run(
        ["git", "status", "--porcelain"], capture_output=True, text=True, check=False
    )
    dirty = bool(state.stdout.strip()) if state.returncode == 0 else None
    environment = {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "cpu": _cpu_model(),
        "logical_cpus": os.cpu_count(),
        "git_commit": commit,
        "dirty_worktree": dirty,
        "documa_version": __version__,
        "batch_storage": str(args.workspace)
        if args.workspace
        else tempfile.gettempdir(),
    }
    with tempfile.TemporaryDirectory(prefix="documa-scale-results-") as directory:
        tiers = []
        for size in args.sizes:
            path = Path(directory) / f"{size}.json"
            command = [
                sys.executable,
                "-B",
                str(Path(__file__).resolve()),
                "--output",
                str(path),
                "--worker",
                str(size),
            ]
            if args.workspace:
                command.extend(("--workspace", str(args.workspace)))
            subprocess.run(command, check=True)
            tier = json.loads(path.read_text(encoding="utf-8"))
            tiers.append(tier)
            print(
                f"{size:>7} docs | {tier['ingest_docs_per_second']:>9.1f} docs/s | "
                f"p50 {tier['p50_ms']:.3f} ms | p95 {tier['p95_ms']:.3f} ms | "
                f"SQLite {tier['database_bytes']} bytes | verified 10 sample queries",
                flush=True,
            )
            write_payload(args.output, {"environment": environment, "tiers": tiers})


if __name__ == "__main__":
    main()
