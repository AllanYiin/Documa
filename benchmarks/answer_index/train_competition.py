"""Fit question-grouped ranking and a separate support check on development articles."""

import argparse
import json
from pathlib import Path

import numpy as np

from documa.collections._interval_terms import query, tokenize
from documa.collections._intervals import Engine, Passage
from .partition import load
from .train_reader import export, train


def groups(base, stage, model):
    if stage == "screen":
        articles = load(base, "fit")[210:]
    elif stage == "rank":
        articles = load(base, "fit")[210:] + load(base, "gate")[:30]
    elif stage == "support":
        articles = load(base, "gate")[30:]
    else:
        articles = load(base, "calibrate")
    for article in articles:
        for p in article["paragraphs"]:
            terms, offsets = tokenize(p["context"])
            doc = Passage([terms])
            for qa in p["qas"]:
                gold = qa["answers"]
                if not gold and stage in ("screen", "rank"):
                    continue
                q = query(qa["question"])
                if not q:
                    continue
                spans = set()
                for answer in gold:
                    start = answer["answer_start"]
                    end = start + len(answer["text"])
                    ids = [
                        i for i, (a, b) in enumerate(offsets) if b > start and a < end
                    ]
                    if ids:
                        spans.add((ids[0], ids[-1]))
                if stage == "screen":
                    buf = model.interval_rows(doc, q, False)
                    width = 65
                else:
                    width, buf = model.training(doc, q, stage != "rank")
                raw = np.frombuffer(buf, "<f4").reshape(-1, width + 2)
                if not len(raw):
                    continue
                labels = np.array(
                    [(int(a), int(b)) in spans for a, b in raw[:, :2]], dtype=np.int32
                )
                if stage in ("screen", "rank") and (not labels.any() or labels.all()):
                    continue
                yield raw[:, 2:], labels, bool(gold)


def matrix(base, stage, model):
    rows, labels, answerable = zip(*groups(base, stage, model))
    sizes = [len(r) for r in rows]
    print(stage, len(sizes), sum(sizes), flush=True)
    return np.concatenate(rows), np.concatenate(labels), sizes, np.array(answerable)


def ranking(x, y, sizes, rounds, leaves):
    import lightgbm as lgb

    params = dict(
        objective="lambdarank",
        lambdarank_truncation_level=5,
        learning_rate=0.12,
        num_leaves=leaves,
        max_depth=6,
        min_data_in_leaf=35,
        max_bin=63,
        feature_fraction=0.9,
        num_threads=6,
        seed=712,
        deterministic=True,
        force_col_wise=True,
        verbosity=-1,
    )
    return export(
        lgb.train(params, lgb.Dataset(x, label=y, group=sizes), num_boost_round=rounds)
    )


def fit(base, output):
    package = Path(__file__).resolve().parents[2] / "src/documa/collections"
    original = json.loads((package / "interval_profile.json").read_bytes())
    endpoints = {key: original[key] for key in ("start", "end")}
    path = output / "screen.json"
    x, y, sizes, _ = matrix(base, "screen", Engine(json.dumps(endpoints)))
    screen = ranking(x, y, sizes, 12, 15)
    path.write_text(json.dumps(screen, ensure_ascii=False), encoding="utf8")
    del x, y
    from documa.collections._intervals import Competition

    profile = {"version": 1, "screen": json.loads(path.read_bytes())}

    def model():
        return Competition(json.dumps(original), json.dumps(profile))

    x, y, sizes, _ = matrix(base, "rank", model())
    profile["rank"] = ranking(x, y, sizes, 80, 19)
    x, y, _, _ = matrix(base, "support", model())
    profile["support"] = export(train(x, y, 70, 15))
    x, y, _, possible = matrix(base, "calibrate", model())
    from documa.collections.reading_index import NativeForest

    forest = NativeForest(
        [
            [tuple(n) if isinstance(n, list) else n for n in tree]
            for tree in profile["support"]
        ]
    )
    scores = np.asarray(forest.scores(x.tolist()), dtype=np.float32)
    # Contradictions are always vetoed, including during threshold selection.
    scores[x[:, -1] == 1] = -np.inf
    cutoff = np.quantile(scores[~possible], 0.90, method="higher")
    profile["cutoff"] = float(cutoff)
    chosen = scores > cutoff
    print(
        "calibration",
        cutoff,
        "correct",
        y[chosen].sum(),
        "precision",
        y[chosen].mean(),
        "negative rejection",
        1 - chosen[~possible].mean(),
    )
    (output / "competition_profile.json").write_bytes(
        json.dumps(
            profile, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        ).encode()
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("base", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(exist_ok=True, parents=True)
    fit(args.base, args.output)
