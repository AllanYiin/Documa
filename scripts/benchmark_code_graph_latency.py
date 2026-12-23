"""Compare CodeGraph builds and complete responses on a fixed, separate source tree."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import statistics
import tempfile
from contextlib import closing, contextmanager
from pathlib import Path
from time import perf_counter

import documa.codegraph as graph
from documa.core.token_counting import TiktokenCounter


def timed(fn, **kwargs):
    start = perf_counter()
    result = fn(**kwargs)
    return result, round((perf_counter() - start) * 1000, 4)


def digest(result):
    return hashlib.sha256(json.dumps(result, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def table_hashes(path):
    """Check logical rows, independent of SQLite page and index layout."""
    tables = {}
    with closing(sqlite3.connect(path)) as conn:
        for table, in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
            columns = list(conn.execute(f'PRAGMA table_info("{table}")'))
            keys = sorted((c[5], c[0] + 1) for c in columns if c[5])
            order = ",".join(str(pos) for _, pos in keys)
            condition = "WHERE key != 'updated_at'" if table == "metadata" else ""
            hashed = hashlib.sha256()
            for row in conn.execute(f'SELECT * FROM "{table}" {condition} ORDER BY {order}'):
                hashed.update(json.dumps(row, ensure_ascii=False).encode())
            tables[table] = hashed.hexdigest()
    return tables


@contextmanager
def scratch(parent):
    cwd = Path.cwd()
    with tempfile.TemporaryDirectory(dir=parent) as temp:
        os.chdir(temp)
        try:
            yield ".documa"
        finally:
            os.chdir(cwd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repository", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--baseline", type=Path)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be positive")
    args.repository = args.repository.resolve()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    cases = json.loads((Path(__file__).resolve().parents[1] / "tests/fixtures/codegraph/queries.json").read_text(encoding="utf-8"))
    documents = [p for case in cases if case["mode"] == "cross_source" for p in case["expected"]]
    counter = TiktokenCounter("o200k_base")
    counter.count("warm tokenizer")
    samples, outputs = {}, {}

    def record(name, ms):
        samples.setdefault(name, []).append(ms)

    def collect(name, result):
        if result.get("status") == "error":
            raise RuntimeError(result)
        value = digest(result)
        if outputs.setdefault(name, value) != value:
            raise RuntimeError(f"Unstable result for {name}")

    for run in range(args.runs):
        with scratch(args.report.parent) as directory:
            options = dict(root=args.repository, store_dir=directory, source_roots=["src"], document_paths=documents)
            sync, elapsed = timed(graph.sync_code_graph, **options)
            record("cold", elapsed)
            if not sync["changed"] or not sync["parsed"]:
                raise RuntimeError(sync)
            collect("graph", {k: sync[k] for k in ("generation", "coverage", "changes", "parsed", "node_count", "edge_count")})
            if run == 0:
                tables = table_hashes(sync["index_path"])
                collect("tables", tables)
            noop, elapsed = timed(graph.sync_code_graph, **options)
            if noop["parsed"] or noop["changed"]:
                raise RuntimeError(noop)
            record("noop", elapsed)

            def measure(group, fn, **extra):
                for case in cases:
                    options = {"query": case["query"], **extra}
                    if "symbol" in case:
                        options["symbols"] = [case["symbol"]]
                    result, ms = timed(fn, **options)
                    record(group, ms)
                    record(group + "/" + case["mode"], ms)
                    if group == "pinned_context":
                        if result["graphFreshness"] != "snapshot" or result["budgetReceipt"]["used"] > 2000:
                            raise RuntimeError(result)
                        continue
                    if group == "snapshot":
                        assert result["graphFreshness"] == "snapshot"
                        result.update(graphFreshness="verified", freshness={"state": "fresh"})
                        group_key = "explore"
                    else:
                        group_key = group
                    collect(group_key + "/" + case["id"], result)

            shared = dict(workspace_id=sync["workspace_id"], store_dir=directory)
            measure("explore", graph.query_code_graph, intent="explore", **shared)
            measure("context", graph.code_context, intent="explore", token_counter=counter, **shared)
            measure("lookup", graph.query_code_graph, **shared)
            if hasattr(graph, "CodeGraphSnapshot"):
                start = perf_counter()
                with graph.CodeGraphSnapshot(**shared) as snapshot:
                    record("prepare", (perf_counter() - start) * 1000)
                    measure("snapshot", snapshot.query)
                    measure("pinned_context", snapshot.context, token_counter=counter)

    baseline = json.loads(args.baseline.read_text(encoding="utf-8")) if args.baseline else None
    if baseline and outputs != baseline["outputs"]:
        raise RuntimeError([k for k in outputs if outputs[k] != baseline["outputs"].get(k)])
    medians = {k: statistics.median(v) for k, v in samples.items()}
    report = dict(generation=sync["generation"], files=sync["parsed"], nodes=sync["node_count"],
                  edges=sync["edge_count"], median_ms=medians, samples_ms=samples, outputs=outputs, tables=tables)
    if baseline:
        report["speedup"] = {k: round(baseline["median_ms"][k.replace("snapshot", "explore").replace("pinned_", "")] / ms, 2)
                             for k, ms in medians.items() if k != "prepare"}
    args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(medians, report.get("speedup"))


if __name__ == "__main__":
    main()
