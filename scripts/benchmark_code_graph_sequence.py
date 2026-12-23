"""Measure a sequence of distinct lexical queries including snapshot open and JSON output."""

import argparse
import hashlib
import json
import random
import statistics
from contextlib import closing, nullcontext
from pathlib import Path
from time import perf_counter

import documa.codegraph as graph
from documa.codegraph.store import open_code_graph


def sample_questions(workspace, store, count):
    with closing(open_code_graph(workspace, store)) as conn:
        rows = conn.execute(
            "SELECT docstring FROM nodes WHERE kind IN ('function','method','class') "
            "AND docstring IS NOT NULL ORDER BY qualified_name,node_id"
        )
        prompts = [row[0].strip().splitlines()[0] for row in rows if row[0].strip()]
    unique = sorted({text for text in prompts if len(text.split()) >= 5})
    return random.Random(20261223).sample(unique, count)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace")
    parser.add_argument("store", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--baseline", type=Path, help="Use a snapshot and compare with these live results.")
    parser.add_argument("--count", type=int, default=200)
    args = parser.parse_args()
    questions = sample_questions(args.workspace, args.store, args.count)
    live = not args.baseline
    options = dict(workspace_id=args.workspace, store_dir=args.store)
    elapsed, outputs = [], []
    start = perf_counter()
    with nullcontext() if live else graph.CodeGraphSnapshot(**options) as reader:
        prepared = perf_counter()
        for query in questions:
            t = perf_counter()
            if live:
                result = graph.query_code_graph(**options, query=query, intent="explore")
            else:
                result = reader.query(query)
            encoded = json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode()
            elapsed.append((perf_counter() - t) * 1000)
            outputs.append(encoded)
    total = (perf_counter() - start) * 1000
    hashes = []
    nonempty = 0
    for encoded in outputs:
        result = json.loads(encoded)
        if result["graphFreshness"] != ("verified" if live else "snapshot"):
            raise RuntimeError(result)
        if result["freshness"] != {"state": "fresh" if live else "snapshot"}:
            raise RuntimeError(result)
        del result["graphFreshness"], result["freshness"]
        nonempty += bool(result["nodes"])
        hashes.append(hashlib.sha256(json.dumps(result, sort_keys=True, ensure_ascii=False).encode()).hexdigest())
    report = dict(count=len(questions), nonempty=nonempty, total_ms=total, open_ms=(prepared-start)*1000,
                  median_ms=statistics.median(elapsed), samples_ms=elapsed,
                  questions_sha256=hashlib.sha256(json.dumps(questions, ensure_ascii=False).encode()).hexdigest(),
                  results_sha256=hashlib.sha256("".join(hashes).encode()).hexdigest())
    if args.baseline:
        baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
        for key in ("questions_sha256", "results_sha256"):
            if baseline[key] != report[key]:
                raise RuntimeError(f"Mismatch in {key}")
        report["speedup"] = baseline["total_ms"] / total
    args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print({k: v for k, v in report.items() if k != "samples_ms"})


if __name__ == "__main__":
    main()
