"""Offline fitting only. Learn span order and answerability on disjoint article groups."""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from collections import Counter, defaultdict
from random import Random
from time import perf_counter

import numpy as np
from documa.collections._reading_features import Passage, analyze, examples
from .partition import load, sha, TRAIN_SHA


def learn_terms(articles):
    # Each article votes once. Only recurring lexical substitutions
    # observed in several distinct articles can expand a posting list.
    frequency = Counter()
    co = Counter()
    seen = Counter()
    for article in articles:
        terms = set()
        pairs = set()
        for p in article["paragraphs"]:
            passage = Passage()
            passage.add(0, p["context"])
            terms.update(passage.postings)
            for qa in p["qas"]:
                if not qa["answers"]:
                    continue
                q = analyze(qa["question"])
                if not q:
                    continue
                offset = qa["answers"][0]["answer_start"]
                for sentence in passage.lines:
                    if sentence.start <= offset < sentence.start + len(sentence.text):
                        for a in q.terms - sentence.content:
                            if len(a) > 2 and a.isalpha():
                                seen[a] += 1
                                for b in sentence.content - q.terms:
                                    if (
                                        len(b) > 2
                                        and b.isalpha()
                                        and b not in sentence.names
                                        and b not in ("not", "without", "never", "none", "except", "neither")
                                    ):
                                        pairs.add((a, b))
                        break
        frequency.update(terms)
        co.update(pairs)
    neighbors = defaultdict(list)
    for (a, b), votes in co.items():
        if votes >= 6 and frequency[b] >= 6 and votes / seen[a] > 0.09 and votes / frequency[b] > 0.04:
            neighbors[a].append((votes / (1 + frequency[b] ** 0.5), b))
    links = {key: [b for _, b in sorted(items, reverse=True)[:3]] for key, items in sorted(neighbors.items())}
    return dict(sorted((w, n) for w, n in frequency.items() if n >= 5 and w.isalpha())), links


def generate(job):
    output, part, number, articles = job
    frequency, links = json.loads((output / "lexical.json").read_bytes())
    rng = Random(20261223 + number)
    data = []
    labels = []
    ends = []
    possible = []
    total = 0
    for article in articles:
        for p in article["paragraphs"]:
            passage = Passage()
            passage.add(0, p["context"])
            for qa in p["qas"]:
                gold = qa["answers"]
                if part == "fit" and not gold:
                    continue
                q = analyze(qa["question"], links)
                rows = list(examples(q, passage.select(q), frequency)) if q else []
                correct = {(g["answer_start"], g["answer_start"] + len(g["text"])) for g in gold}
                keep = []
                positives = []
                for s, a, b, row in rows:
                    if (s.start + s.prefix[a], s.start + s.ends[b]) in correct:
                        positives.append(row)
                    else:
                        keep.append(row)
                if part == "fit" and len(keep) > 32:
                    keep = rng.sample(keep, 32)
                data.extend(keep)
                data.extend(positives)
                labels.extend([0] * len(keep) + [1] * len(positives))
                total += len(rows)
                ends.append(len(data))
                possible.append(bool(gold))
    path = output / f"{part}-{number}.npz"
    np.savez(
        path,
        x=np.asarray(data, dtype=np.float32),
        y=np.asarray(labels, dtype=np.uint8),
        ends=ends,
        possible=possible,
    )
    return path, len(ends), total, len(data)


def train(x, y, iterations, leaves):
    import lightgbm as lgb

    params = dict(
        objective="binary",
        metric="binary_logloss",
        learning_rate=0.095,
        num_leaves=leaves,
        max_depth=8,
        min_data_in_leaf=60,
        max_bin=63,
        feature_fraction=0.84,
        num_threads=8,
        seed=42,
        deterministic=True,
        force_col_wise=True,
        verbosity=-1,
    )
    return lgb.train(params, lgb.Dataset(x, label=y), num_boost_round=iterations)


def export(model):
    def flatten(tree):
        nodes = []

        def visit(node):
            index = len(nodes)
            nodes.append(None)
            if "leaf_value" in node:
                nodes[index] = round(node["leaf_value"], 9)
            else:
                if node["decision_type"] != "<=":
                    raise ValueError("Expected a numeric split")
                nodes[index] = [
                    node["split_feature"],
                    node["threshold"],
                    visit(node["left_child"]),
                    visit(node["right_child"]),
                ]
            return index

        visit(tree)
        return nodes

    return [flatten(t["tree_structure"]) for t in model.dump_model()["tree_info"]]


def gate_rows(files, ranker):
    features = []
    labels = []
    possible = []
    for path in files:
        with np.load(path) as block:
            x, y = block["x"], block["y"]
            scores = ranker.predict(x, raw_score=True, num_threads=8)
            start = 0
            for end, answerable in zip(block["ends"], block["possible"], strict=True):
                if start == end:
                    features.append([0.0] * (x.shape[1] + 3))
                    labels.append(0)
                    possible.append(bool(answerable))
                    continue
                subset = scores[start:end]
                best = subset.argmax() + start
                runner = np.partition(subset, -2)[-2] if end - start > 1 else -30
                features.append([*x[best], scores[best], scores[best] - runner, min(end - start, 500)])
                labels.append(int(y[best]))
                possible.append(bool(answerable))
                start = end
    return np.asarray(features, np.float32), np.asarray(labels), np.asarray(possible)


def main(folder, workers):
    start = perf_counter()
    cache = folder / "features"
    cache.mkdir(exist_ok=True)
    frequency, links = learn_terms(load(folder, "fit"))
    print("lexical", len(frequency), len(links), flush=True)
    (cache / "lexical.json").write_text(json.dumps([frequency, links], ensure_ascii=False), encoding="utf-8")
    files = {}
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for part in ("fit", "gate", "calibrate"):
            docs = load(folder, part)
            jobs = [(cache, part, i, docs[i::24]) for i in range(24)]
            all_rows = list(pool.map(generate, jobs))
            files[part] = [row[0] for row in all_rows]
            print(
                part,
                [sum(row[i] for row in all_rows) for i in (1, 2, 3)],
                round(perf_counter() - start, 2),
                flush=True,
            )
    x = np.concatenate([np.load(p)["x"] for p in files["fit"]])
    y = np.concatenate([np.load(p)["y"] for p in files["fit"]])
    ranker = train(x, y, 140, 31)
    print("ranker", len(x), sum(y.tolist()), round(perf_counter() - start, 2), flush=True)
    gate_x, gate_y, _ = gate_rows(files["gate"], ranker)
    gate = train(gate_x, gate_y, 65, 15)
    print("gate", len(gate_x), round(perf_counter() - start, 2), flush=True)
    val, correct, answerable = gate_rows(files["calibrate"], ranker)
    score = gate.predict(val, raw_score=True, num_threads=8)
    score[val[:, -1] == 0] = -100
    points = {}
    for target in (0.8, 0.9, 0.92, 0.95, 0.98, 0.99):
        cutoff = float(np.quantile(score[~answerable], target, method="higher"))
        accept = score > cutoff
        points[str(target)] = dict(
            cutoff=cutoff,
            correct=int(sum(accept & correct.astype(bool))),
            precision=float(correct[accept].mean()),
            recall=float(correct[accept].sum() / answerable.sum()),
            reject=float((~accept[~answerable]).mean()),
        )
    print("calibrate", len(val), points, flush=True)
    output = dict(
        frequency=frequency,
        links=links,
        version=2,
        source=TRAIN_SHA,
        threshold=points["0.9"]["cutoff"],
        curve=points,
        ranker=export(ranker),
        gate=export(gate),
    )
    data = json.dumps(output, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    (folder / "reading_profile.json").write_bytes(data)
    print("profile", len(data), sha(data), round(perf_counter() - start, 2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--workers", type=int, default=7)
    options = parser.parse_args()
    main(options.folder, options.workers)
