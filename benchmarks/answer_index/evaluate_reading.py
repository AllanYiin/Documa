"""One-shot natural reading evaluation. The source and learned profile must be sealed before prediction."""

from __future__ import annotations

import argparse
import gzip
import json
from collections import Counter, defaultdict
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from documa.collections._answer_rules import DEFAULT, plan
from documa.collections.answer_index import FactIndex, extract, resolve
from documa.collections.collection_store import CollectionStore, _header, _identity_generation
from documa.collections.reading_index import EvidenceReader, ReadingIndex, NativeForest
from .blind import ROOT, digest, normalize, outcome, pack, summary, write, source_hashes
from .partition import load, sha
from .replay import compare, guard_offline

NEWS_SHA = "66bfb10cab2029bbc7d1afaece20c35fac341b1c179d15b70fde22a207f096ae"
HERE = Path(__file__).resolve().parent


def freeze(folder):
    paths = [HERE / n for n in ("train_reader.py", "evaluate_reading.py", "partition.py")]
    paths += [
        ROOT / "src/documa/collections" / n
        for n in ("reading_profile.json", "_reading_features.py", "reading_index.py", "collection_store.py")
    ]
    paths += [ROOT / "native/reading" / n for n in ("src/lib.rs", "Cargo.toml", "Cargo.lock")]
    return {
        "implementation": {
            **source_hashes(),
            **{p.relative_to(ROOT).as_posix(): sha(p.read_bytes()) for p in paths},
        },
        "corpus": json.loads((folder / "parts.json").read_bytes()),
        "news": NEWS_SHA,
        "primary": "standard",
        "requested_calibration_rejection": 0.90,
        "timer": "single request + UTF-8 JSON, randomized path order, no shared transaction",
    }


def read_inputs(folder, name):
    if name == "news":
        path = folder / "NewsQA.jsonl.gz"
        if sha(path.read_bytes()) != NEWS_SHA:
            raise ValueError("Unexpected news source")
        with gzip.open(path, "rt", encoding="utf8") as f:
            for line in f:
                obj = json.loads(line)
                if "header" not in obj:
                    yield "NewsQA", obj["context"], obj["qas"]
    else:
        for article in load(folder, name):
            for p in article["paragraphs"]:
                yield article["title"], p["context"], p["qas"]


def previous_data(folder):
    texts = set()
    questions = set()

    def add(text, qs):
        texts.add(sha(normalize(text).encode()))
        questions.update(sha(normalize(q["question"]).encode()) for q in qs)

    for part in ("fit", "gate", "calibrate"):
        for _, text, qs in read_inputs(folder, part):
            add(text, qs)
    old = json.loads((folder.parent / "blind/dev-v2.0.json").read_bytes())
    for article in old["data"]:
        for p in article["paragraphs"]:
            add(p["context"], p["qas"])
    return texts, questions


def baseline(store, doc, question):
    """Identical English rules on one supplied passage, with no prebuilt lexical postings."""
    with store.connection(reuse=True) as conn:
        conn.execute("BEGIN")
        generation = _identity_generation(conn, _header(conn))
        source = store.read_document_at(conn, doc, [], full=True)
    if len(question) > 240 or not question.strip():
        return {"status": "error", "code": "invalid_question", "answer": None}
    reader = EvidenceReader()
    facts = list(extract(doc, source.pages[0].blocks[0], DEFAULT, prose=reader))
    query = plan(question)
    result = resolve(
        question, generation, lambda k, t: [f for f in facts if f.kind == k and f.key == t], query
    )
    if result.get("reason") == "unsupported_question" or (
        result.get("reason") == "no_evidence"
        and query
        and query.kind == "number"
        and not query.op
        and question.lower().startswith(("what is ", "how long "))
    ):
        return reader.find(question, (doc,), generation) or result
    return result


def answers(record, name, text):
    if name != "news":
        return record["answers"]
    gold = []
    for item in record["detected_answers"]:
        for start, end in item["char_spans"]:
            answer = text[start : end + 1]
            if normalize(answer) == normalize(item["text"]):
                gold.append({"answer_start": start, "text": answer})
    if not gold:
        # The MRQA dev set is extractive. Never turn an annotation discrepancy into a negative.
        for target in record["answers"]:
            if target and (start := text.find(target)) >= 0:
                gold.append({"answer_start": start, "text": target})
    if not gold:
        raise ValueError("No usable news annotations")
    return gold


def run(folder, name):
    prior, questions = previous_data(folder)
    docs = {}
    requests = []
    positions = []
    excluded = Counter()
    for i, (_, text, qs) in enumerate(read_inputs(folder, name)):
        if sha(normalize(text).encode()) in prior:
            excluded["passage_overlap_questions"] += len(qs)
            continue
        doc = f"doc-{i}"
        docs[doc] = [text]
        for j, q in enumerate(qs):
            if sha(normalize(q["question"]).encode()) in questions:
                excluded["question_overlap"] += 1
                continue
            requests.append((doc, q["question"]))
            positions.append((i, j))
    results = [None] * len(requests)
    rng = Random(32117)
    order = list(range(len(requests)))
    rng.shuffle(order)
    encode = json.JSONEncoder(ensure_ascii=False, separators=(",", ":")).encode
    start = perf_counter_ns()
    with TemporaryDirectory(dir=folder) as tmp:
        path = pack(Path(tmp), docs)
        stage = perf_counter_ns()
        with (
            CollectionStore.open(path) as store,
            FactIndex(store) as previous,
            ReadingIndex(store) as current,
        ):
            ready = perf_counter_ns()
            check = current.revision_check
            for index in order:
                doc, q = requests[index]
                timings = {}
                replies = {}
                paths = ["previous", "current", "reread"]
                rng.shuffle(paths)
                for route in paths:
                    t = perf_counter_ns()
                    if route == "current":
                        response = current.ask(q, (doc,))
                    elif route == "previous":
                        response = previous.ask(q, (doc,))
                    else:
                        response = baseline(store, doc, q)
                    serialized = encode(response).encode("utf8")
                    timings[route] = (perf_counter_ns() - t) / 1e6
                    replies[route] = serialized
                if replies["current"] != replies["reread"]:
                    raise RuntimeError(f"Mismatch between prebuilt and on-demand reader at {index}")
                results[index] = (json.loads(replies["previous"]), json.loads(replies["current"]), timings)
    # The answer paths have completed and the index is closed before using the labels.
    source = list(read_inputs(folder, name))
    scores = defaultdict(Counter)
    breakdown = defaultdict(Counter)
    reasons = defaultdict(Counter)
    timings = defaultdict(lambda: {"reference": [], "index": []})
    old_times = {"reference": [], "index": []}
    for (doc, _), (i, j), (old, new, t) in zip(requests, positions, results, strict=True):
        title, text, qs = source[i]
        gold = answers(qs[j], name, text)
        before = outcome(old, doc, docs[doc], gold)
        current = outcome(new, doc, docs[doc], gold)
        scores["previous"][before] += 1
        scores["current"][current] += 1
        breakdown[title][current] += 1
        reasons[new.get("reason", new.get("kind", "error"))][current] += 1
        for key in ("all", current):
            timings[key]["reference"].append(t["reread"])
            timings[key]["index"].append(t["current"])
        if before == current == "correct_answer":
            old_times["reference"].append(t["previous"])
            old_times["index"].append(t["current"])
    return {
        "dataset": name,
        "excluded": dict(excluded),
        "documents": len(docs),
        "questions": len(requests),
        "native": NativeForest is not None,
        "version_check": check,
        "packing_ms": (stage - start) / 1e6,
        "build_both_ms": (ready - stage) / 1e6,
        "scores": {k: summary(v) for k, v in scores.items()},
        "reread_vs_index": {k: compare(v) for k, v in timings.items()},
        "previous_vs_current_common_correct": compare(old_times) if old_times["index"] else None,
        "by_reason": {k: dict(v) for k, v in reasons.items()},
        "by_article": {k: dict(v) for k, v in breakdown.items()},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("seal", "blind", "news", "calibrate"))
    parser.add_argument("folder", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    stamp = freeze(args.folder)
    if args.mode == "seal":
        write(args.manifest, stamp)
    else:
        if stamp != json.loads(args.manifest.read_bytes()):
            raise RuntimeError("Freeze changed")
        guard = guard_offline()
        result = run(args.folder, args.mode)
        if guard or stamp != freeze(args.folder):
            raise RuntimeError("Freeze or offline violation")
        result["blocked_attempts"] = guard
        result["seal"] = digest(args.manifest.read_bytes())
        write(args.output, result)
        print(result["scores"])
