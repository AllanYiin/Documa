"""Sealed V5/V6 comparison. Keep labels out of both query paths and candidate generation."""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import re
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from documa.collections._reading_features import analyze, examples
from documa.collections.collection_store import CollectionStore
from documa.collections.cascade_index import CascadeIndex
from documa.collections.interval_index import IntervalIndex
from .blind import ROOT, normalize, outcome, pack, summary, write
from .evaluate_reading import answers, previous_data, read_inputs
from .evaluate_cascade import freeze as freeze_v5, records as v5_records, token_f1
from .partition import sha
from .replay import compare, guard_offline


SOURCES = {
    "reviews": ("reviews.zip", "f1e79aaf5a95dd2631726245a2669752f4177e7dc0c78d5238c4a240d3d7371a"),
    "trivia": ("trivia.gz", "faf8add436de5a5fa81071a4e7190850d7e9a20acc811439e8a127ba8ec25640"),
}
HERE = Path(__file__).resolve().parent


def freeze(folder):
    previous = freeze_v5(folder.parent / "v5")
    if previous != json.loads((HERE / "cascade-freeze.json").read_bytes()):
        raise RuntimeError("Previous baseline changed")
    paths = [Path(__file__).resolve(), HERE / "train_intervals.py"]
    paths.extend(
        ROOT / "native/intervals" / name
        for name in ("Cargo.toml", "Cargo.lock", "src/lib.rs", "src/interval.rs", "src/forest.rs")
    )
    paths.extend(
        ROOT / "src/documa/collections" / name
        for name in ("_interval_terms.py", "interval_index.py", "interval_profile.json")
    )
    return {
        "v5": previous,
        "inputs": {k: v[1] for k, v in SOURCES.items()},
        "files": {p.relative_to(ROOT).as_posix(): sha(p.read_bytes()) for p in paths},
        "quality": "all non-overlap examples; normalized exact answer and source citation",
        "recall": "all answerable; exact normalized span at the annotated location before abstention, top 1/5/24 and all",
        "timing": "independent live asks, UTF-8 JSON included, paired common correct; diagnostic pass untimed",
    }


def records(folder, name):
    filename, checksum = SOURCES[name]
    path = folder / filename
    if sha(path.read_bytes()) != checksum:
        raise ValueError("Corpus changed")
    if name == "trivia":
        with gzip.open(path, "rt", encoding="utf-8") as stream:
            for line in stream:
                record = json.loads(line)
                if "header" not in record:
                    yield "TriviaQA", record["context"], record["qas"]
    else:
        with zipfile.ZipFile(path) as archive:
            files = sorted(f for f in archive.namelist() if f.endswith("/splits/test.csv"))
            if len(files) != 6:
                raise ValueError("Expected six domains")
            for f in files:
                with io.TextIOWrapper(archive.open(f), encoding="utf-8-sig", newline="") as stream:
                    for row in csv.DictReader(stream):
                        # Preserve the coordinates of real evidence. No label sentinel may enter the index.
                        text = row["review"].replace("ANSWERNOTFOUND", " " * 14).rstrip()
                        yield f.split("/")[-3], text, [row]


def labels(record, name, text):
    if name == "trivia":
        return answers(record, "news", text)
    if record["human_ans_spans"].strip() == "ANSWERNOTFOUND":
        return []
    match = re.fullmatch(r"\(\s*(\d+)\s*,\s*(\d+)\s*\)", record["human_ans_indices"])
    if not match:
        raise ValueError("Unknown answer coordinates")
    a, b = map(int, match.groups())
    span = text[a:b]
    if not span.strip():
        raise ValueError("Empty annotated span in an answerable review")
    # The text field may be retokenized. Use precisely the supplied raw character range.
    return [{"text": span, "answer_start": a}]


def seen(folder):
    base = folder.parent / "v4"
    texts, questions = previous_data(base)
    for source, part in (
        (read_inputs(base, "blind"), True),
        (read_inputs(base, "news"), True),
        (v5_records(folder.parent / "v5", "quac"), False),
        (v5_records(folder.parent / "v5", "nq"), False),
    ):
        for record in source:
            text, qs = record[1:] if part else record
            texts.add(sha(normalize(text).encode()))
            questions.update(sha(normalize(q["question"]).encode()) for q in qs)
    # Include prior local development prompts as well.
    for filename in ("pcb.json", "pcb-expanded.json"):
        for cases in json.loads((HERE / filename).read_bytes()).values():
            questions.update(sha(normalize(case[1]).encode()) for case in cases)
    return texts, questions


def v5_candidates(reader, doc, question):
    prose = reader._prose
    q = analyze(question, prose.links)
    passage = prose.docs.get(doc)
    if not q or not q.kind or not passage:
        return []
    rows = list(examples(q, passage.select(q), prose.frequency))
    if not rows:
        return []
    scores = prose.ranker.scores([row[3] for row in rows])
    spans = []
    for i in sorted(range(len(rows)), key=scores.__getitem__, reverse=True):
        s, a, b, _ = rows[i]
        spans.append((s.source[1], s.start + s.prefix[a], s.start + s.ends[b]))
    return spans


def hit_rank(text, locations, gold):
    targets = [(g["answer_start"], g["answer_start"] + len(g["text"]), normalize(g["text"])) for g in gold]
    for rank, (block, a, b) in enumerate(locations, 1):
        if block != "b0" or not 0 <= a < b <= len(text):
            raise ValueError("Invalid candidate location")
        for left, right, value in targets:
            if left < b and a < right and value and normalize(text[a:b]) == value:
                return rank
    return 0


def predict(folder, docs, tasks):
    rng = Random(776021)
    encode = json.JSONEncoder(ensure_ascii=False, separators=(",", ":")).encode
    # Limit the working set. Each request is scoped to one entire supplied passage.
    builds = Counter()
    answers_by_id = {}
    for offset in range(0, len(tasks), 400):
        batch = list(range(offset, min(offset + 400, len(tasks))))
        rng.shuffle(batch)
        subset = {tasks[i][0]: docs[tasks[i][0]] for i in batch}
        with TemporaryDirectory(dir=folder) as tmp:
            with CollectionStore.open(pack(Path(tmp), subset)) as store:
                t = perf_counter_ns()
                with CascadeIndex(store) as old:
                    builds["v5"] += (perf_counter_ns() - t) / 1e6
                    t = perf_counter_ns()
                    with IntervalIndex(store) as new:
                        builds["v6"] += (perf_counter_ns() - t) / 1e6
                        if old.generation != new.generation:
                            raise ValueError("Generation mismatch")
                        readers = {"v5": old, "v6": new}
                        for i in batch:
                            doc, _, _, q = tasks[i]
                            pred = {}
                            order = list(readers)
                            rng.shuffle(order)
                            for k in order:
                                t = perf_counter_ns()
                                response = readers[k].ask(q, (doc,))
                                raw = encode(response).encode("utf-8")
                                elapsed = (perf_counter_ns() - t) / 1e6
                                pred[k] = (json.loads(raw), elapsed)
                            answers_by_id[i] = pred
                        # Measure diagnostic coverage separately, even on unanswerable requests.
                        for i in batch:
                            doc, _, _, q = tasks[i]
                            loc = new.candidates(q, doc).get("locations", [])
                            pred = answers_by_id[i]
                            pred["v6"] += (loc,)
                            pred["v5"] += (v5_candidates(old, doc, q) if len(q) <= 240 else [],)
    return answers_by_id, dict(builds)


def evaluate(folder, name):
    prior_text, prior_questions = seen(folder)
    docs = {}
    tasks = []
    omitted = Counter()
    for i, (_, text, qs) in enumerate(records(folder, name)):
        if sha(normalize(text).encode()) in prior_text:
            omitted["passage_overlap_questions"] += len(qs)
            continue
        for j, row in enumerate(qs):
            q = row["question"]
            if sha(normalize(q).encode()) in prior_questions:
                omitted["question_overlap"] += 1
                continue
            doc = f"doc-{i}"
            docs[doc] = [text]
            tasks.append((doc, i, j, q))
    replies, build = predict(folder, docs, tasks)
    # Only at this point are the held-out annotations used.
    source = list(records(folder, name))
    metrics = defaultdict(lambda: defaultdict(Counter))
    timings = defaultdict(lambda: {"reference": [], "index": []})
    reasons = defaultdict(Counter)
    changes = Counter()
    for pos, (doc, i, j, _) in enumerate(tasks):
        domain, text, qs = source[i]
        gold = labels(qs[j], name, text)
        long = bool(gold) and all(len(normalize(a["text"]).split()) > 12 for a in gold)
        verdicts = {}
        for version, (answer, ms, spans) in replies[pos].items():
            label = outcome(answer, doc, docs[doc], gold)
            rank = hit_rank(text, spans, gold) if gold else 0
            verdicts[version] = label
            if version == "v6":
                reasons[answer.get("reason", answer.get("kind", "error"))][label] += 1
            for section in ["all", domain, "long"] if long else ["all", domain]:
                s = metrics[section][version]
                s[label] += 1
                if gold:
                    s["locations"] += len(spans)
                    for k in (1, 5, 24):
                        s[f"hit_at_{k}"] += int(0 < rank <= k)
                    s["hit"] += int(rank > 0)
                    if answer["status"] == "answered":
                        s["f1"] += max(token_f1(answer["answer"], g["text"]) for g in gold)
        before, after = (verdicts["v5"], verdicts["v6"])
        changes[before + "->" + after] += 1
        for group in ["all"] + ([before] if before == after else []):
            timings[group]["reference"].append(replies[pos]["v5"][1])
            timings[group]["index"].append(replies[pos]["v6"][1])
    report = {}
    for section, pair in metrics.items():
        report[section] = {}
        for v, row in pair.items():
            result = summary(
                Counter(
                    {
                        k: c
                        for k, c in row.items()
                        if k not in ("f1", "locations", "hit") and not k.startswith("hit_at_")
                    }
                )
            )
            n = result["answerable"]
            result["abstention_rate"] = (row["missed"] + row["correct_abstain"]) / (
                n + result["unanswerable"]
            )
            if n:
                result.update(
                    {k: row[k] / n for k in ("locations", "hit_at_1", "hit_at_5", "hit_at_24", "hit", "f1")}
                )
                result["candidate_hits"] = row["hit"]
            report[section][v] = result
    return {
        "source": name,
        "documents": len(docs),
        "questions": len(tasks),
        "excluded": dict(omitted),
        "total_build_ms": build,
        "scores": report,
        "changes": dict(changes),
        "paired": {k: compare(v) for k, v in timings.items()},
        "reasons": {k: dict(v) for k, v in reasons.items()},
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["seal", *SOURCES])
    p.add_argument("folder", type=Path)
    p.add_argument("manifest", type=Path)
    p.add_argument("--output", type=Path)
    args = p.parse_args()
    stamp = freeze(args.folder)
    if args.mode == "seal":
        write(args.manifest, stamp)
    else:
        if stamp != json.loads(args.manifest.read_bytes()):
            raise ValueError("Changed implementation")
        guard = guard_offline()
        result = evaluate(args.folder, args.mode)
        if guard or stamp != freeze(args.folder):
            raise RuntimeError("Offline or freeze violation")
        write(args.output, {**result, "blocked_attempts": guard, "seal": sha(args.manifest.read_bytes())})
        print(result["scores"]["all"], result["paired"].get("correct_answer"))
