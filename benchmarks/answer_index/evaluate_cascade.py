"""Compare two frozen readers on unseen QuAC and MRQA Natural Questions examples."""

import argparse
import gzip
import json
from collections import Counter, defaultdict
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from documa.collections.cascade_index import CascadeIndex
from documa.collections.collection_store import CollectionStore
from documa.collections.reading_index import ReadingIndex, NativeForest
from .blind import ROOT, normalize, outcome, pack, summary, write
from .evaluate_reading import freeze as v4_freeze, previous_data, read_inputs, answers
from .partition import sha
from .replay import compare, guard_offline, stats

SOURCES = {
    "quac": ("val_v0.2.json", "09e622916280ba04c9352acb1bc5bbe80f11a2598f6f34e934c51d9e6570f378"),
    "nq": (
        "NaturalQuestionsShort.jsonl.gz",
        "2ba8b2181b520f81b49d62c0e4a23819f33d5dec0e8cf4a623edcda0feb73530",
    ),
}


def freeze(folder):
    paths = [
        Path(__file__).resolve(),
        ROOT / "src/documa/collections/cascade_index.py",
        ROOT / "src/documa/collections/cascade_profile.json",
        Path(__file__).with_name("train_cascade.py"),
    ]
    prior = v4_freeze(folder.parent / "v4")
    if prior != json.loads(Path(__file__).with_name("reading-freeze.json").read_bytes()):
        raise ValueError("V4 implementation changed")
    return {
        "prior": prior,
        "files": {p.relative_to(ROOT).as_posix(): sha(p.read_bytes()) for p in paths},
        "external": {k: v[1] for k, v in SOURCES.items()},
        "policy": "standard",
        "metric": "normalized exact match with gold location in cited text; no dialogue history",
        "timing": "paired V4 vs V5 on common correct answers, independent calls with UTF-8 JSON",
    }


def records(folder, name):
    filename, checksum = SOURCES[name]
    path = folder / filename
    if sha(path.read_bytes()) != checksum:
        raise ValueError("Unexpected corpus")
    if name == "quac":
        for article in json.loads(path.read_bytes())["data"]:
            for p in article["paragraphs"]:
                yield p["context"].rstrip().removesuffix("CANNOTANSWER").rstrip(), p["qas"]
    else:
        with gzip.open(path, "rt", encoding="utf8") as f:
            for line in f:
                record = json.loads(line)
                if "header" not in record:
                    yield record["context"], record["qas"]


def labels(name, row, text):
    if name == "nq":
        return answers(row, "news", text)
    annotations = row["answers"]
    spans = [answer for answer in annotations if answer["text"].strip() != "CANNOTANSWER"]
    if not annotations:
        raise ValueError("Missing annotations")
    # Tie goes to abstention. Never include the final sentinel in the passage.
    return spans if len(spans) * 2 > len(annotations) else []


def held_out(folder, name):
    v4 = folder.parent / "v4"
    old_text, old_questions = previous_data(v4)
    for previous in ("blind", "news"):
        for _, text, qs in read_inputs(v4, previous):
            old_text.add(sha(normalize(text).encode()))
            old_questions.update(sha(normalize(q["question"]).encode()) for q in qs)
    docs = {}
    tasks = []
    omitted = Counter()
    for i, (text, questions) in enumerate(records(folder, name)):
        if sha(normalize(text).encode()) in old_text:
            omitted["duplicate_source_questions"] += len(questions)
            continue
        doc = f"doc-{i}"
        for j, q in enumerate(questions):
            if sha(normalize(q["question"]).encode()) in old_questions:
                omitted["duplicate_question"] += 1
                continue
            docs[doc] = [text]
            tasks.append((doc, i, j, q["question"]))
    return docs, tasks, dict(omitted)


def token_f1(prediction, expected):
    a = Counter(normalize(prediction).split())
    b = Counter(normalize(expected).split())
    return 2 * sum((a & b).values()) / max(1, sum(a.values()) + sum(b.values()))


def evaluate(folder, name):
    docs, tasks, omitted = held_out(folder, name)
    rng = Random(97573)
    serialized = json.JSONEncoder(ensure_ascii=False, separators=(",", ":")).encode
    order = list(range(len(tasks)))
    rng.shuffle(order)
    predictions = [None] * len(tasks)
    versions = ("v4", "v5")
    builds = {}
    with TemporaryDirectory(dir=folder) as work:
        target = pack(Path(work), docs)
        with CollectionStore.open(target) as store:
            start = perf_counter_ns()
            with ReadingIndex(store) as old:
                builds["v4"] = (perf_counter_ns() - start) / 1e6
                start = perf_counter_ns()
                with CascadeIndex(store) as new:
                    builds["v5"] = (perf_counter_ns() - start) / 1e6
                    if old.generation != new.generation:
                        raise ValueError("Snapshot changed")
                    readers = {"v4": old, "v5": new}
                    for pos in order:
                        doc, _, _, query = tasks[pos]
                        results = {}
                        paths = list(versions)
                        rng.shuffle(paths)
                        for key in paths:
                            start = perf_counter_ns()
                            result = readers[key].ask(query, (doc,))
                            reply = serialized(result).encode("utf8")
                            duration = (perf_counter_ns() - start) / 1e6
                            results[key] = (json.loads(reply), duration)
                        predictions[pos] = results
    # No answers or annotations enter either index. Only score after both stores close.
    gold = list(records(folder, name))
    counts = {k: Counter() for k in versions}
    reasons = defaultdict(Counter)
    common = defaultdict(lambda: {"reference": [], "index": []})
    correct = {k: [] for k in versions}
    first = {k: Counter() for k in versions}
    partial = Counter()
    long_answers = 0
    both = Counter()
    for (doc, i, j, _), results in zip(tasks, predictions, strict=True):
        target = labels(name, gold[i][1][j], docs[doc][0])
        if target and all(len(normalize(item["text"]).split()) > 12 for item in target):
            long_answers += 1
        outcomes = {}
        for key, (reply, ms) in results.items():
            label = outcome(reply, doc, docs[doc], target)
            if target and reply["status"] == "answered":
                partial[key] += max(token_f1(reply["answer"], item["text"]) for item in target)
            counts[key][label] += 1
            outcomes[key] = label
            if j == 0:
                first[key][label] += 1
            if key == "v5":
                reasons[reply.get("reason", reply.get("kind", "error"))][label] += 1
            if label == "correct_answer":
                correct[key].append(ms)
        before, after = outcomes["v4"], outcomes["v5"]
        both[before + "->" + after] += 1
        for group in ["all"] + ([before] if before == after else []):
            common[group]["reference"].append(results["v4"][1])
            common[group]["index"].append(results["v5"][1])
    return {
        "source": name,
        "documents": len(docs),
        "questions": len(tasks),
        "excluded": omitted,
        "native": NativeForest is not None,
        "build_ms": builds,
        "scores": {k: summary(v) for k, v in counts.items()},
        "all_references_over_12_words": long_answers,
        "answerable_token_f1": {k: partial[k] / max(1, summary(v)["answerable"]) for k, v in counts.items()},
        "first_question_only": {k: summary(v) for k, v in first.items() if v},
        "changes": dict(both),
        "reasons": {k: dict(v) for k, v in reasons.items()},
        "correct_by_version": {k: stats(v) if v else None for k, v in correct.items()},
        "paired": {k: compare(v) for k, v in common.items()},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("seal", *SOURCES))
    parser.add_argument("folder", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    frozen = freeze(args.folder)
    if args.mode == "seal":
        write(args.manifest, frozen)
    else:
        if frozen != json.loads(args.manifest.read_bytes()):
            raise ValueError("Reader or benchmark changed after freeze")
        attempts = guard_offline()
        report = evaluate(args.folder, args.mode)
        if attempts or frozen != freeze(args.folder):
            raise RuntimeError("Offline or freeze violation")
        report["blocked_attempts"] = attempts
        report["seal"] = sha(args.manifest.read_bytes())
        write(args.output, report)
        print(report["scores"])
