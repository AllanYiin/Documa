"""Paired, in-process playback with the same fact extraction on both paths."""

from __future__ import annotations

import argparse
import json
import math
import random
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from documa.collections.collection_store import CollectionStore, _header, _identity_generation
from documa.collections.answer_index import FactIndex, resolve, extract
from documa.collections._answer_rules import DEFAULT, plan


def reference(store, conn, generation, question, scope):
    """Retrieve all candidate blocks and hydrate each document's hits together."""
    query = plan(question)
    anchor = query.condition or query.key if query else question
    alternatives = list(DEFAULT.alternatives(anchor))
    if query and query.op == "difference":
        alternatives.extend(DEFAULT.alternatives(query.operand))
    facts = _retrieve(store, conn, scope, alternatives)
    if query and query.kind == "number":
        requested = {query.key, query.operand} if query.op == "difference" else {query.key}
        links = {
            (f.document_id, DEFAULT.key(f.value)) for f in facts if f.kind == "alias" and f.key in requested
        }
        for doc, key in links:
            facts.extend(_retrieve(store, conn, (doc,), list(DEFAULT.alternatives(key))))

    def lookup(kind, key):
        return [f for f in facts if f.kind == kind and f.key == key]

    return resolve(question, generation, lookup, query)


def _retrieve(store, conn, scope, alternatives):
    hits = defaultdict(list)
    offset = 0
    while True:
        result = store.search_at(
            conn,
            query_groups=[alternatives],
            document_ids=list(scope),
            keep_duplicate_sources=True,
            limit=100,
            offset=offset,
            stable_order=True,
            explain_groups=False,
        )
        if result["status"] != "ok":
            raise RuntimeError(result)
        for hit in result["results"]:
            hits[hit["registry_document_id"]].append(hit["block_id"])
        if not result["has_more"]:
            break
        offset += len(result["results"])
    facts = []
    for doc, blocks in hits.items():
        ir = store.read_document_at(conn, doc, blocks)
        for page in ir.pages:
            for block in page.blocks:
                facts.extend(extract(doc, block))

    return facts


def cases(store):
    fixture = json.loads(Path(__file__).with_name("pcb.json").read_text(encoding="utf-8"))
    fixture.update(json.loads(Path(__file__).with_name("pcb-expanded.json").read_text(encoding="utf-8")))
    with store.connection() as conn:
        docs = {
            json.loads(r[1])["source_name"]: r[0]
            for r in conn.execute("SELECT document_id,entry FROM packed_documents WHERE status='active'")
        }
    for group, items in fixture.items():
        for names, question, *expected in items:
            if isinstance(names, str):
                names = [names]
            yield group, (question, tuple(docs[name] for name in names)), expected


def correct(conn, case, result):
    group, (_, scope), expected = case
    if group in ("unknown", "negative"):
        return (
            result["status"] == "unknown"
            and result["reason"] == expected[0]
            and result["answer"] == "不知道"
            and result["citation"] is None
        )
    if result["status"] != "answered":
        return False
    citation = result["citation"]
    rows = conn.execute(
        """
        SELECT payload FROM packed_fragments JOIN packed_documents USING(document_id,revision)
        WHERE status='active' AND document_id=? AND kind='page_blocks' AND identity=?
    """,
        (citation["document_id"], citation["source_block_id"]),
    ).fetchall()
    if len(rows) != 1:
        return False
    block = json.loads(rows[0][0])
    raw = block["text"]["raw_text"]
    quote = raw[citation["start_char"] : citation["end_char"]]
    if group == "inference":
        evidence = expected[2]
        if result.get("derivation") != {"source": evidence, "operator": expected[3], "operand": expected[4]}:
            return False
    else:
        evidence = result["answer"]
    if result["kind"] == "cause":
        step = result["derivation"].get("intermediate")
        if step and step not in quote:
            return False
    return (
        citation["document_id"] in scope
        and citation["page"] == block["page_number"] == expected[1]
        and result["answer"] == expected[0]
        and evidence in quote
        and quote == citation["quote"]
    )


def stats(values):
    return {
        "n": len(values),
        "p50_ms": median(values),
        "p95_ms": sorted(values)[math.ceil(0.95 * len(values)) - 1],
    }


def compare(samples):
    result = {path: stats(values) for path, values in samples.items()}
    for key in ("p50_ms", "p95_ms"):
        result["speedup_" + key[:-3]] = result["reference"][key] / result["index"][key]
    result["both_at_least_100x"] = min(result["speedup_p50"], result["speedup_p95"]) >= 100
    result["pairs_at_least_100x"] = sum(
        old >= 100 * new for old, new in zip(samples["reference"], samples["index"], strict=True)
    )
    return result


def replay(store, rounds, *, single_only=False, codec="json", live_probe=True):
    if codec == "orjson":
        from orjson import dumps as encode
    else:
        dumps = json.JSONEncoder(ensure_ascii=False, separators=(",", ":")).encode

        def encode(result):
            return dumps(result).encode("utf-8")

    start = perf_counter_ns()
    index = FactIndex(store, live_probe=live_probe)
    build_ms = (perf_counter_ns() - start) / 1e6
    tests = list(cases(store))

    def run(path, requests, pinned=None):
        if len(requests) == 1 and pinned is None:
            if path == "index":
                result = index.ask(*requests[0])
            else:
                with store.connection(reuse=True) as conn:
                    conn.execute("BEGIN")
                    generation = _identity_generation(conn, _header(conn))
                    if generation != index.generation:
                        raise RuntimeError("Collection changed during playback")
                    result = reference(store, conn, generation, *requests[0])
            encode(result)
            return [result]

        def collect(lookup):
            results = []
            for request in requests:
                if pinned is not None:
                    start = perf_counter_ns()
                result = lookup(*request)
                encode(result)
                results.append(result)
                if pinned is not None:
                    pinned[path].append((perf_counter_ns() - start) / 1e6)
            return results

        if path == "index":
            with index.snapshot() as lookup:
                return collect(lookup)
        with store.connection(reuse=True) as conn:
            conn.execute("BEGIN")
            generation = _identity_generation(conn, _header(conn))
            if generation != index.generation:
                raise RuntimeError("Collection changed during playback")
            return collect(lambda q, scope: reference(store, conn, generation, q, scope))

    paths = ("reference", "index")
    report = {
        "generation": index.generation,
        "codec": codec,
        "independent_request_check": index.revision_check,
        "documents": len(index.documents),
        "blocks": index.block_count,
        "keys": len(index.postings),
        "facts": sum(map(len, index.postings.values())),
        "build_ms": build_ms,
        "rounds": rounds,
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "sqlite": sqlite3.sqlite_version,
        "quality": {},
        "timings": {},
    }
    paired = []
    for group in dict.fromkeys(test[0] for test in tests):
        selected = [test for test in tests if test[0] == group]
        results = {}
        for path in paths:
            answers = run(path, [test[1] for test in selected])
            with store.connection() as conn:
                failures = [
                    test[1][0]
                    for test, answer in zip(selected, answers, strict=True)
                    if not correct(conn, test, answer)
                ]
            results[path] = {
                "total": len(selected),
                "correct": len(selected) - len(failures),
                "answered": sum(r["status"] == "answered" for r in answers),
                "failures": failures,
            }
        report["quality"][group] = results
        if any(r["failures"] for r in results.values()):
            raise RuntimeError((group, results))
        paired.extend(selected)

    rng = random.Random(17)
    combined = {key: [] for key in paths}
    answerable = {key: [] for key in paths}
    modes = list(report["quality"])
    if not single_only:
        modes.extend(["batch", "pinned_all"])
    for mode in modes:
        samples = {key: [] for key in paths}
        selected = [case for case in paired if mode in ("batch", "pinned_all") or case[0] == mode]
        for iteration in range(rounds):
            rng.shuffle(selected)
            groups = [selected] if mode in ("batch", "pinned_all") else [[c] for c in selected]
            for position, group in enumerate(groups):
                requests = [c[1] for c in group]
                order = list(paths)
                if (iteration + position) % 2:
                    order.reverse()
                for path in order:
                    start = perf_counter_ns()
                    answers = run(path, requests, samples if mode == "pinned_all" else None)
                    if mode != "pinned_all":
                        samples[path].append((perf_counter_ns() - start) / 1e6)
                    with store.connection(reuse=True) as conn:
                        if not all(
                            correct(conn, case, answer) for case, answer in zip(group, answers, strict=True)
                        ):
                            raise RuntimeError("Incorrect answer or citation during timed replay")
        if mode in report["quality"]:
            for key in paths:
                combined[key].extend(samples[key])
                if mode not in ("unknown", "negative"):
                    answerable[key].extend(samples[key])
        report["timings"][mode] = compare(samples)
    report["timings"]["all_single"] = compare(combined)
    if answerable["index"]:
        report["timings"]["answerable_single"] = compare(answerable)
    # Same independent calls, alternating by round instead of by request.
    # No transaction, question cache or batch API is shared across calls.
    stream = {key: [] for key in paths}
    for iteration in range(rounds):
        rng.shuffle(paired)
        for path in paths[:: (-1 if iteration % 2 else 1)]:
            results = []
            for _, request, _ in paired:
                start = perf_counter_ns()
                response = run(path, [request])[0]
                stream[path].append((perf_counter_ns() - start) / 1e6)
                results.append(response)
            with store.connection(reuse=True) as conn:
                if not all(correct(conn, c, r) for c, r in zip(paired, results, strict=True)):
                    raise RuntimeError("Independent stream validation failed")
    report["timings"]["stream_single"] = compare(stream)
    index.close()
    return report


def guard_offline():
    """Process-wide guard for a dedicated benchmark process only."""
    from documa.search import hnsw, retrievers
    from documa.search.e5 import E5Encoder

    blocked = {"anthropic", "openai", "ollama", "llama_cpp", "onnxruntime", "torch", "transformers", "vllm"}
    attempted = []

    def deny(*args, **kwargs):
        attempted.append("vector")
        raise RuntimeError("Unexpected vector retrieval")

    def audit(event, args):
        if event in {"socket.connect", "socket.getaddrinfo", "subprocess.Popen", "os.system"} or (
            event == "import" and args[0].split(".")[0] in blocked
        ):
            attempted.append(event)
            raise RuntimeError(event)

    if blocked.intersection(sys.modules):
        raise RuntimeError("A model runtime is already loaded")
    E5Encoder.__init__ = hnsw.search = hnsw.vectorize = retrievers.request_candidates = deny
    sys.addaudithook(audit)
    return attempted


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("store", type=Path)
    parser.add_argument("--rounds", type=int, default=10)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--single-only", action="store_true")
    parser.add_argument("--sqlite-check", action="store_true")
    parser.add_argument("--codec", choices=("json", "orjson"), default="json")
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("Expected positive --rounds")
    attempts = guard_offline()
    with CollectionStore.open(args.store) as packed:
        report = replay(
            packed,
            args.rounds,
            single_only=args.single_only,
            codec=args.codec,
            live_probe=not args.sqlite_check,
        )
    if attempts:
        raise RuntimeError(attempts)
    report["blocked_attempts"] = attempts
    content = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        with args.output.open("x", encoding="utf-8") as target:
            target.write(content + "\n")
    else:
        print(content)
