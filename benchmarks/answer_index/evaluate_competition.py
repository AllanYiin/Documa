"""Freeze first. Pair independent V6/V7 calls, then score the fixed predictions."""

import argparse
import gzip
import json
import re
import tarfile
from collections import Counter, defaultdict
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from documa.collections import CollectionStore, CompetitionIndex, IntervalIndex
from documa.collections._interval_terms import query
from .blind import ROOT, SQUAD_SHA256, normalize, outcome, pack, summary, write
from .evaluate_cascade import token_f1
from .evaluate_intervals import HERE, hit_rank, records, seen
from .partition import sha
from .replay import compare, guard_offline

INPUTS = {
    "DROP": "3f7b6b8131cd523d4451e98cf24adc53a92519763597261d28ae83f3920849ab",
    "DuoRC.ParaphraseRC": "aeb8b9a31044be2ba3d62a456d61b2d447ff76dabe6fa77260b6efed0fb4c010",
    "RACE": "c620ca043c78504ea02d1cef494207c6c76a5e5dedd7976f5fed5eb9724864b8",
    "RelationExtraction": "845668398356208246605fa1f363de63b45848c946d56514edcc8d00d12530ea",
    "TextbookQA": "1e861f197e739ead1947c60fa0917a02205dd48a559502194d7085ccd8608b64",
    "QASPER": "72a52a41193e2838b8074f80ac074b94f956b84886c36a61c58a7df4171bdd72",
}
VERSIONS = ("v6", "v7")


def freeze():
    paths = [Path(__file__).resolve(), HERE / "train_competition.py"]
    paths += [
        HERE / (name + ".py")
        for name in (
            "blind",
            "evaluate_intervals",
            "evaluate_cascade",
            "evaluate_reading",
            "partition",
            "replay",
            "train_reader",
        )
    ]
    paths += list((ROOT / "native/intervals/src").glob("*.rs"))
    paths += [ROOT / "native/intervals" / name for name in ("Cargo.lock", "Cargo.toml")]
    package = ROOT / "src/documa/collections"
    paths += [
        package / name
        for name in (
            "competition_index.py",
            "competition_profile.json",
            "interval_profile.json",
            "interval_index.py",
            "_interval_terms.py",
            "reading_profile.json",
            "_reading_features.py",
            "collection_store.py",
            "answer_index.py",
            "_answer_revision.py",
            "_answer_rules.py",
            "_answer_prose.py",
        )
    ]
    return {
        "implementation": {
            p.relative_to(ROOT).as_posix(): sha(p.read_bytes()) for p in sorted(paths)
        },
        "new_inputs": INPUTS,
        "replay": SQUAD_SHA256,
        "protocol": "All MRQA dev; QASPER consensus negatives or unanimous single-span extractive with local text. "
        "Exclude exact normalized old questions/passages, keep errors. Fixed threshold. No tuning.",
        "metric": "Answer exact match with verified source and overlapping gold span; abstention only for explicit unknown.",
        "timing": "Both correct on same question. Randomized independent live calls incl UTF-8 JSON. "
        "Median and p95 ratios and count >=100x. Native stage measured separately.",
    }


def input_records(folder, name):
    if name == "squad":
        path = folder.parent / "blind/dev-v2.0.json"
        if sha(path.read_bytes()) != SQUAD_SHA256:
            raise ValueError("Changed replay")
        for article in json.loads(path.read_bytes())["data"]:
            for p in article["paragraphs"]:
                yield p["context"], p["qas"]
        return
    path = folder / (
        "qasper-test-and-evaluator-v0.3.tgz" if name == "QASPER" else name + ".jsonl.gz"
    )
    if sha(path.read_bytes()) != INPUTS[name]:
        raise ValueError("Changed input: " + name)
    if name == "QASPER":
        with tarfile.open(path) as archive:
            (member,) = [
                m
                for m in archive
                if m.isfile() and m.name.split("/")[-1] == "qasper-test-v0.3.json"
            ]
            for paper in json.load(archive.extractfile(member)).values():
                parts = [paper.get("title"), paper.get("abstract")]
                for section in paper["full_text"]:
                    parts.extend([section.get("section_name"), *section["paragraphs"]])
                yield "\n".join(p for p in parts if p), paper["qas"]
    else:
        with gzip.open(path, "rt", encoding="utf8") as f:
            for line in f:
                record = json.loads(line)
                if "header" not in record:
                    yield record["context"], record["qas"]


def annotations(name, text, row):
    if name == "squad":
        return row["answers"]
    if name == "QASPER":
        votes = [a["answer"] for a in row["answers"]]
        if votes and all(a["unanswerable"] for a in votes):
            return []
        if not votes or any(
            a["unanswerable"] or len(a["extractive_spans"]) != 1 for a in votes
        ):
            return None
        targets = {a["extractive_spans"][0].strip() for a in votes}
    else:
        aligned = []
        for item in row["detected_answers"]:
            for start, end in item["char_spans"]:
                part = text[start : end + 1]
                if part.strip() and normalize(part) == normalize(item["text"]):
                    aligned.append({"answer_start": start, "text": part})
        if aligned:
            return aligned
        targets = set(row["answers"])
    spans = [
        {"answer_start": m.start(), "text": m[0]}
        for t in sorted(targets)
        if t.strip()
        for m in re.finditer(re.escape(t), text, flags=re.IGNORECASE)
    ]
    if not spans and name != "QASPER":
        raise ValueError("Unaligned MRQA annotations must not count as negatives")
    return spans or None


def prior(folder):
    passages, questions = seen(folder)
    for dataset in ("trivia", "reviews"):
        for _, text, rows in records(folder.parent / "v6", dataset):
            passages.add(sha(normalize(text).encode()))
            questions.update(sha(normalize(r["question"]).encode()) for r in rows)
    return passages, questions


def predict(folder, docs, tasks):
    rng = Random(71903)
    encode = json.JSONEncoder(ensure_ascii=False, separators=(",", ":")).encode
    builds = Counter()
    fixed = {}
    native = {"reference": [], "index": []}
    for offset in range(0, len(tasks), 250):
        batch = list(range(offset, min(offset + 250, len(tasks))))
        rng.shuffle(batch)
        subset = {tasks[i][0]: docs[tasks[i][0]] for i in batch}
        with (
            TemporaryDirectory(dir=folder) as tmp,
            CollectionStore.open(pack(Path(tmp), subset)) as store,
        ):
            begin = perf_counter_ns()
            with IntervalIndex(store) as old:
                builds["v6"] += (perf_counter_ns() - begin) / 1e6
                begin = perf_counter_ns()
                with CompetitionIndex(store) as new:
                    builds["v7"] += (perf_counter_ns() - begin) / 1e6
                    if old.generation != new.generation:
                        raise RuntimeError("Different generations")
                    readers = {"v6": old, "v7": new}
                    for i in batch:
                        doc, _, _, question = tasks[i]
                        order = list(VERSIONS)
                        rng.shuffle(order)
                        fixed[i] = {}
                        for key in order:
                            t = perf_counter_ns()
                            answer = readers[key].ask(question, (doc,))
                            raw = encode(answer).encode("utf8")
                            elapsed = (perf_counter_ns() - t) / 1e6
                            fixed[i][key] = [json.loads(raw), elapsed, []]
                    # Keep diagnostics outside user-facing timing. No answer annotations here.
                    for i in batch:
                        doc, _, _, question = tasks[i]
                        terms = query(question) if len(question) <= 240 else None
                        if not terms or doc not in old._prose.docs:
                            continue
                        order = list(VERSIONS)
                        rng.shuffle(order)
                        for key in order:
                            reader = readers[key]._prose
                            t = perf_counter_ns()
                            reader.engine.infer(reader.docs[doc], terms, False)
                            elapsed = (perf_counter_ns() - t) / 1e6
                            native["reference" if key == "v6" else "index"].append(
                                elapsed
                            )
                            fixed[i][key][2] = reader.inspect(doc, question)
                        if sorted(fixed[i]["v6"][2]) != sorted(fixed[i]["v7"][2]):
                            raise AssertionError("Candidate pool drift")
    return fixed, dict(builds), compare(native) if native["index"] else None


def assess(answer, doc, texts, gold):
    label = outcome(answer, doc, texts, gold)
    if label == "correct_answer" and "answer_start" in answer["citation"]:
        c = answer["citation"]
        a, b = c["answer_start"], c["answer_end"]
        if not (
            c["start_char"] <= a < b <= c["end_char"]
            and texts[0][a:b] == answer["answer"]
            and hit_rank(texts[0], [("b0", a, b)], gold)
        ):
            return "wrong"
    return label


def evaluate(folder, name, old_sets, totals):
    docs, tasks = {}, []
    excluded = Counter()
    for i, (text, rows) in enumerate(input_records(folder, name)):
        if sha(normalize(text).encode()) in old_sets[0]:
            excluded["passage_overlap"] += len(rows)
            continue
        for j, row in enumerate(rows):
            question = row["question"]
            if sha(normalize(question).encode()) in old_sets[1]:
                excluded["question_overlap"] += 1
                continue
            doc = f"doc-{i}"
            docs[doc] = [text]
            tasks.append((doc, i, j, question))
    replies, builds, native = predict(folder, docs, tasks)
    # Only after every prediction is fixed do we consider answerability and span annotations.
    source = list(input_records(folder, name))
    counts = {v: Counter() for v in VERSIONS}
    extra = {v: Counter() for v in VERSIONS}
    samples = defaultdict(lambda: {"reference": [], "index": []})
    transitions = Counter()
    scored = 0
    for idx, (doc, i, j, _) in enumerate(tasks):
        text, rows = source[i]
        gold = annotations(name, text, rows[j])
        if gold is None:
            excluded["non_extractive_mixed_or_unaligned"] += 1
            continue
        scored += 1
        labels = []
        for key in VERSIONS:
            answer, ms, locations = replies[idx][key]
            label = assess(answer, doc, docs[doc], gold)
            labels.append(label)
            counts[key][label] += 1
            detail = extra[key]
            rank = hit_rank(text, locations, gold) if gold else 0
            n = len(locations)
            detail["spans"] += n
            detail["rank_trees"] += (
                85 * n
                if key == "v6"
                else 12 * n + (165 * min(16, max(1, n // 4)) if n else 0)
            )
            detail["top1"] += int(rank == 1)
            detail["top5"] += int(0 < rank <= 5)
            detail["pool_hits"] += int(rank > 0)
            if rank == 1 and label == "missed":
                detail["missed_top1"] += 1
            # SQuAD text-only metrics, distinct from the stricter source-grounded outcome.
            if answer["status"] != "error":
                pred = answer["answer"] if answer["status"] == "answered" else ""
                targets = [a["text"] for a in gold if normalize(a["text"])] or [""]
                exact = max(int(normalize(pred) == normalize(t)) for t in targets)
                detail["exact"] += exact
                detail["f1"] += max(exact, max(token_f1(pred, t) for t in targets))
        transitions["->".join(labels)] += 1
        for group in ["all"] + ([labels[0]] if labels[0] == labels[1] else []):
            samples[group]["reference"].append(replies[idx]["v6"][1])
            samples[group]["index"].append(replies[idx]["v7"][1])
            totals[group]["reference"].append(replies[idx]["v6"][1])
            totals[group]["index"].append(replies[idx]["v7"][1])
    metrics = {}
    for v in VERSIONS:
        row = summary(counts[v])
        n = row["answerable"]
        row.update(
            abstention_rate=(counts[v]["correct_abstain"] + counts[v]["missed"])
            / scored,
            text_em=extra[v]["exact"] / scored,
            text_f1=extra[v]["f1"] / scored,
            first=extra[v]["top1"] / n if n else None,
            diagnostic=dict(extra[v]),
        )
        metrics[v] = row
    return {
        "documents": len(docs),
        "predicted": len(tasks),
        "scored": scored,
        "excluded": dict(excluded),
        "build_ms": builds,
        "scores": metrics,
        "changes": dict(transitions),
        "paired": {k: compare(s) for k, s in samples.items()},
        "native_infer": native,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["seal", "squad", "blind"])
    parser.add_argument("folder", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    stamp = freeze()
    if args.mode == "seal":
        write(args.manifest, stamp)
        return
    if stamp != json.loads(args.manifest.read_bytes()):
        raise ValueError("Frozen implementation changed")
    guard = guard_offline()
    replay = args.mode == "squad"
    old = (set(), set()) if replay else prior(args.folder)
    results = {}
    totals = defaultdict(lambda: {"reference": [], "index": []})
    for name in ["squad"] if replay else INPUTS:
        results[name] = evaluate(args.folder, name, old, totals)
        print(name, results[name]["scored"], flush=True)
    if guard or stamp != freeze():
        raise RuntimeError("Offline guard or freeze failed")
    write(
        args.output,
        {
            "seal": sha(args.manifest.read_bytes()),
            "blocked_attempts": guard,
            "pooled": {k: compare(s) for k, s in totals.items()},
            "report": results,
        },
    )


if __name__ == "__main__":
    main()
