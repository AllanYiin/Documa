"""Fit transparent boundary, interval and abstention trees on previously used articles only."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from documa.collections._intervals import Passage, Engine
from documa.collections._interval_terms import tokenize, query
from .partition import load, sha
from .train_reader import train, export


def rows(folder, stage, profile):
    subset = "fit" if stage == "tokens" else "calibrate" if stage == "calibrate" else "gate"
    articles = load(folder, subset)
    if stage == "tokens":
        articles = articles[:210]
    if subset == "gate":
        articles = load(folder, "fit")[210:] + articles[:30] if stage == "rank" else articles[30:]
    model = Engine(json.dumps(profile))
    rng = np.random.default_rng(490)
    for article in articles:
        for p in article["paragraphs"]:
            terms, offsets = tokenize(p["context"])
            doc = Passage([terms])
            for qa in p["qas"]:
                expected = qa["answers"]
                if not expected and stage in ("rank", "tokens"):
                    continue
                q = query(qa["question"])
                if not q:
                    continue
                spans = set()
                for answer in expected:
                    start = answer["answer_start"]
                    end = start + len(answer["text"])
                    ids = [i for i, (a, b) in enumerate(offsets) if b > start and a < end]
                    if ids:
                        spans.add((ids[0], ids[-1]))
                if stage == "tokens":
                    raw = np.frombuffer(model.token_rows(doc, q), "<f4").reshape(-1, 56)
                    if len(raw) == 0:
                        continue
                    ids = raw[:, 0].astype(int)
                    a = np.isin(ids, [a for a, b in spans])
                    b = np.isin(ids, [b for a, b in spans])
                    if not a.any() or not b.any():
                        continue
                    keep = a | b | (rng.random(len(raw)) < min(1.0, 29 / len(raw)))
                    yield raw[keep, 1:], a[keep], b[keep]
                else:
                    gate = stage != "rank"
                    raw = np.frombuffer(model.interval_rows(doc, q, gate), "<f4").reshape(
                        -1, 74 if gate else 67
                    )
                    if len(raw) == 0:
                        if gate:
                            yield np.zeros((1, 72), np.float32), [0], [bool(expected)]
                        continue
                    labels = np.asarray([(int(a), int(b)) in spans for a, b in raw[:, :2]])
                    keep = (
                        np.ones(len(raw), bool)
                        if gate
                        else labels | (rng.random(len(raw)) < min(1.0, 28 / len(raw)))
                    )
                    yield raw[keep, 2:], labels[keep], [bool(expected)]


def matrix(folder, stage, profile):
    blocks = list(rows(folder, stage, profile))
    x, y, z = [np.concatenate(v) for v in zip(*blocks)]
    print(stage, x.shape, int(y.sum()), flush=True)
    return x, y, z


def main(base, out, stage):
    start = perf_counter()
    out.mkdir(exist_ok=True)
    model = {}
    if stage in ("tokens", "all"):
        x, a, b = matrix(base, "tokens", model)
        for name, y in (("start", a), ("end", b)):
            model[name] = export(train(x, y, 65, 23))
        (out / "endpoints.json").write_text(json.dumps(model, ensure_ascii=False), encoding="utf8")
        print("endpoints", perf_counter() - start, flush=True)
        if stage == "tokens":
            return
        del x, a, b
    else:
        model = json.loads((out / "endpoints.json").read_bytes())
    x, y, _ = matrix(base, "rank", model)
    model["rank"] = export(train(x, y, 85, 23))
    x, y, _ = matrix(base, "gate", model)
    model["gate"] = export(train(x, y, 60, 13))
    x, y, possible = matrix(base, "calibrate", model)
    from documa.collections.reading_index import NativeForest

    gate = NativeForest([[tuple(n) if isinstance(n, list) else n for n in tree] for tree in model["gate"]])
    scores = np.array(gate.scores(x.tolist()))
    scores[x[:, -1] == 0] = -100
    model["thresholds"] = {}
    for target in (0.80, 0.90, 0.95, 0.99):
        cutoff = float(np.quantile(scores[~possible], target, method="higher"))
        model["thresholds"][str(target)] = cutoff
        decision = scores > cutoff
        print(
            "calibration",
            target,
            cutoff,
            int(y[decision].sum()),
            int(possible.sum()),
            float(y[decision].mean()),
            int(sum(decision & ~possible)),
            flush=True,
        )
    model.update(version=1, cutoff=model["thresholds"]["0.9"])
    data = json.dumps(model, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    (out / "interval_profile.json").write_bytes(data)
    print("done", sha(data), perf_counter() - start)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("base", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--stage", choices=("tokens", "intervals", "all"), default="all")
    a = p.parse_args()
    main(a.base, a.out, a.stage)
