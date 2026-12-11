"""Replay a collection batch, with planned evidence checked against the real IR."""

from __future__ import annotations

import argparse
from collections import defaultdict
from contextlib import nullcontext
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
from time import perf_counter

from documa.collections.sqlite_index import build_collection_index
from documa.core.token_counting import get_local_token_counter, set_token_counter
from documa.interfaces.tools import call_documa_tool, ingest_document_tool


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _build_fixture(root, documents):
    store = root / "store"
    for name, text in documents.items():
        if Path(name).name != name:
            raise ValueError(f"Fixture must use file names: {name}")
        source = root / name
        source.write_text(text, encoding="utf-8")
        result = ingest_document_tool(str(source), store_dir=str(store), keyword_provider="ngram", update_index=False)
        if result["status"] != "ok":
            raise RuntimeError(result)
    result = build_collection_index(store)
    if result["status"] != "ok":
        raise RuntimeError(result)
    return store


def _select(rows, gold):
    suffix = gold.get("block_suffix")
    return [
        row for row in rows
        if row["source"] == gold["source"] and (suffix is None or row["block_id"].endswith("_" + suffix))
    ]


def replay(store, fixture, counter, *, limit, profile="legacy", packed=False):
    traces = []

    def call(name, **arguments):
        response = call_documa_tool(name, arguments)
        payload = response["structuredContent"]
        traces.append((name, arguments, payload))
        if response["isError"]:
            raise RuntimeError(payload)
        return payload

    start = perf_counter()
    scope = {"store_path" if packed else "store_dir": str(store)}
    batch_args = {**scope, "questions": fixture["questions"], "limit": limit}
    if profile == "compact":
        batch_args["response_profile"] = profile
    batch = call("documa_search_collection_batch", **batch_args)
    candidates = defaultdict(list)
    states = {}
    misses = set()
    found = set()
    for _ in range(20):
        if [item["question_id"] for item in batch["items"]] != [part["question_id"] for part in fixture["questions"]]:
            raise RuntimeError("The batch did not preserve the fixture question order")
        references = {row["id"]: row for row in batch.get("evidence", [])}
        for item in batch["items"]:
            question = item["question_id"]
            if item["status"] == "no_hits":
                misses.add(question)
            gold = fixture["evidence"].get(question)
            if gold is not None and question not in found:
                rows = item["candidates"] if profile == "legacy" else [references[ref] for ref in item["refs"]]
                hits = _select(rows, gold)
                for row in hits:
                    candidates[row["document_id"]].append((question, row["block_id"], gold))
                if hits:
                    found.add(question)
        continuation = batch.get("continuation")
        if continuation is None or not set(continuation["question_ids"]) & (fixture["evidence"].keys() - found):
            break
        batch = call("documa_search_collection_batch", **batch_args, cursor=continuation["cursor"])
    else:
        raise RuntimeError("The replay exceeded the maximum number of continuation pages")

    first_evidence_ms = None
    for document, entries in candidates.items():
        block_ids = list(dict.fromkeys(block for _, block, _ in entries))
        read = call("documa_read_blocks", ir_path=document, block_ids=block_ids, total_max_tokens=5000, **scope)
        if len(read["results"]) != len(block_ids):
            raise RuntimeError(f"Unable to read the selected blocks for {document}")
        checks = [
            {"block_id": block, "kind": "text", **{key: gold[key] for key in ("quote", "kind", "row", "column") if key in gold}}
            for _, block, gold in entries
        ]
        checked = call("documa_verify_citation_fragments", ir_path=document, checks=checks, **scope)
        for (question, _, gold), item in zip(entries, checked["items"], strict=True):
            expected = gold.get("state", "verified")
            if states.get(question) != expected:
                states[question] = item["state"]
            if first_evidence_ms is None and item["state"] == "verified":
                first_evidence_ms = (perf_counter() - start) * 1000

    elapsed_ms = (perf_counter() - start) * 1000
    usage = defaultdict(lambda: {"calls": 0, "arguments": 0, "responses": 0})
    for name, arguments, payload in traces:
        usage[name]["calls"] += 1
        usage[name]["arguments"] += counter.count(_json(arguments))
        usage[name]["responses"] += counter.count(_json(payload))
    return {
        "first_evidence_ms": first_evidence_ms,
        "elapsed_ms": elapsed_ms,
        "usage": usage,
        "tool_tokens": sum(row["arguments"] + row["responses"] for row in usage.values()),
        "states": states,
        "no_hits": sorted(misses),
        "passed": states == {
            key: gold.get("state", "verified") for key, gold in fixture["evidence"].items()
        } and set(fixture["no_hits"]) <= set(misses),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=Path(__file__).parent / "collection_fixtures" / "bilingual.json")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--store", type=Path, help="Use an existing indexed corpus instead of building the bundled input")
    source.add_argument("--store-path", type=Path, help="Use a packed Collection")
    parser.add_argument("--warmups", type=int, default=3)
    parser.add_argument("--samples", type=int, default=5)
    parser.add_argument("--limit", type=int, choices=range(1, 6), default=5)
    parser.add_argument("--profile", choices=("legacy", "compact"), default="legacy")
    parser.add_argument("--paired", action="store_true", help="Alternate with the other profile using the same store")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.warmups < 0 or args.samples < 1:
        parser.error("Expected nonnegative warmups and positive samples")
    raw = args.fixture.read_bytes()
    fixture = json.loads(raw)
    if args.store is None and args.store_path is None and not fixture.get("documents"):
        parser.error("This fixture requires a built collection via --store")
    if args.store is not None and not (args.store / "registry.json").is_file():
        parser.error("Expected an existing collection registry")
    counter = get_local_token_counter()
    if counter is None:
        parser.error("A cached local tokenizer is required")
    set_token_counter(counter)
    selected = args.store_path or args.store
    context = tempfile.TemporaryDirectory(prefix="documa-collection-replay-") if selected is None else nullcontext()
    with context as temporary:
        store = selected.resolve() if selected is not None else _build_fixture(Path(temporary), fixture["documents"])
        packed = args.store_path is not None
        registry_sha256 = hashlib.sha256((store / "registry.json").read_bytes()).hexdigest() if not packed else None
        profiles = ("legacy", "compact") if args.paired else (args.profile,)
        for _ in range(args.warmups):
            for profile in profiles:
                replay(store, fixture, counter, limit=args.limit, profile=profile, packed=packed)
        trials = {profile: [] for profile in profiles}
        for sample in range(args.samples):
            order = profiles if sample % 2 == 0 else profiles[::-1]
            for profile in order:
                trials[profile].append(replay(store, fixture, counter, limit=args.limit, profile=profile, packed=packed))
        runs = trials[args.profile]
    report = {
        "ref": subprocess.check_output(["git", "rev-parse", "HEAD"], encoding="utf-8").strip(),
        "fixture_sha256": hashlib.sha256(raw).hexdigest(),
        "registry_sha256": registry_sha256,
        "tokenizer": counter.name,
        "accounting": "serialized tool arguments and structured responses only",
        "warmups": args.warmups,
        "questions": len(fixture["questions"]),
        "runs": runs,
        "profile": args.profile,
        **({"paired": trials} if args.paired else {}),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    passed = all(run["passed"] for tests in trials.values() for run in tests)
    print(_json({"output": str(args.output), "passed": passed}))
    return int(not passed)


if __name__ == "__main__":
    raise SystemExit(main())
