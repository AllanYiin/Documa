"""Post-freeze latency analysis on the same SQuAD split. No gold in either answer path."""

from __future__ import annotations

import argparse
import json
import random
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from documa.collections._answer_prose import ProseIndex
from documa.collections._answer_rules import plan
from documa.collections.answer_index import FactIndex, extract, resolve
from documa.collections.collection_store import CollectionStore, _header, _identity_generation
from .blind import SQUAD_SHA256, digest, outcome, pack, source_hashes, write
from .replay import compare, guard_offline


def reread(store, doc, q):
    # Each source document contains one assigned paragraph. No search or
    # reading of unrelated documents is needed for this baseline.
    with store.connection(reuse=True) as conn:
        conn.execute("BEGIN")
        generation = _identity_generation(conn, _header(conn))
        data = store.read_document_at(conn, doc, [], full=True)
    if len(q) > 240 or not q.strip():
        return {"status": "error", "code": "invalid_question", "answer": None}
    query = plan(q)
    prose = ProseIndex()
    facts = list(extract(doc, data.pages[0].blocks[0], prose=prose))
    result = resolve(
        q, generation, lambda kind, key: [f for f in facts if f.kind == kind and f.key == key], query
    )
    if result.get("reason") == "unsupported_question" or (
        result.get("reason") == "no_evidence"
        and query
        and query.kind == "number"
        and not query.op
        and q.lower().startswith(("what is ", "how long "))
    ):
        return prose.find(q, (doc,), generation) or result
    return result


def run(source, work, first):
    data = source.read_bytes()
    if digest(data) != SQUAD_SHA256 or first["source_hashes"] != source_hashes():
        raise ValueError("Source freeze mismatch")
    docs = {}
    requests = []
    gold = []
    for article in json.loads(data)["data"]:
        for p in article["paragraphs"]:
            doc = f"doc-{len(docs)}"
            docs[doc] = [p["context"]]
            for q in p["qas"]:
                requests.append((doc, q["question"]))
                gold.append(q["answers"])
    sequence = list(range(len(requests)))
    random.Random(398715).shuffle(sequence)
    samples = defaultdict(lambda: {"reference": [], "index": []})
    predictions = [None] * len(sequence)
    encode = json.JSONEncoder(ensure_ascii=False, separators=(",", ":")).encode
    with TemporaryDirectory(dir=work) as folder:
        with CollectionStore.open(pack(Path(folder), docs)) as store, FactIndex(store) as index:
            for pos, i in enumerate(sequence):
                doc, q = requests[i]
                outputs = {}
                times = {}
                for path in ("reference", "index")[:: (-1 if pos % 2 else 1)]:
                    t = perf_counter_ns()
                    result = index.ask(q, (doc,)) if path == "index" else reread(store, doc, q)
                    encoded = encode(result).encode("utf-8")
                    times[path] = (perf_counter_ns() - t) / 1e6
                    outputs[path] = encoded
                if outputs["reference"] != outputs["index"]:
                    raise RuntimeError(f"Implementation mismatch at ordinal {i}")
                predictions[i] = {k: v for k, v in result.items() if k != "generation"}
                category = outcome(result, doc, docs[doc], gold[i])
                for key in ("all", category):
                    for path, value in times.items():
                        samples[key][path].append(value)
            mode = index.revision_check
    checksum = digest(json.dumps(predictions, ensure_ascii=False, sort_keys=True).encode("utf8"))
    if checksum != first["predictions_sha256"]:
        raise RuntimeError("Predictions changed since blind evaluation")
    return {
        "predictions_sha256": checksum,
        "check": mode,
        "timings": {k: compare(v) for k, v in samples.items()},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    first = json.loads(Path(__file__).with_name("squad-blind-results.json").read_text(encoding="utf8"))
    attempts = guard_offline()
    report = run(args.source, args.source.parent, first)
    if attempts:
        raise RuntimeError(attempts)
    write(args.output, report)
