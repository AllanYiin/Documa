"""Fit a small lexical shortlist on the original training partition only."""

from __future__ import annotations

import argparse
from pathlib import Path
import json

import lightgbm as lgb
import numpy as np

from .train_reader import export, train


# Projections of the original scalar feature schema. No question IDs or raw answers.
STATIC = [92, 95, 96, 97, 98, 103, 104, 117, 119, 122, 127, 128, 129, 69, 70, 101, 102]
DYNAMIC = [23, 24, 30, 36, 37, 45, 63, 64, 105, 106, 111, 112, 115, 134, 135]
COLUMNS = STATIC + DYNAMIC


def main(folder, output):
    files = [folder / "features" / f"fit-{i}.npz" for i in range(24)]
    if len(files) != 24:
        raise ValueError("Expected the frozen V4 fit feature shards")
    rows = []
    y = []
    for path in files:
        with np.load(path) as data:
            rows.append(np.ascontiguousarray(data["x"][:, COLUMNS]))
            y.append(data["y"])
    X = np.concatenate(rows)
    targets = np.concatenate(y)
    model = lgb.train(
        dict(
            objective="binary",
            learning_rate=0.19,
            num_threads=8,
            max_bin=63,
            num_leaves=13,
            max_depth=5,
            deterministic=True,
            force_col_wise=True,
            min_data_in_leaf=80,
            seed=42,
            verbosity=-1,
        ),
        lgb.Dataset(X, label=targets),
        num_boost_round=36,
    )
    profile = {
        "columns": COLUMNS,
        "fit": json.loads((folder / "parts.json").read_bytes())["fit"]["sha256"],
        "screen": export(model),
    }
    print("fit", len(targets), flush=True)
    totals = {k: 0 for k in (4, 8, 12, 16, 24)}
    count = 0
    for path in sorted((folder / "features").glob("calibrate-*.npz")):
        with np.load(path) as data:
            scores = model.predict(np.ascontiguousarray(data["x"][:, COLUMNS]), raw_score=True, num_threads=8)
            start = 0
            for end in data["ends"]:
                label = data["y"][start:end]
                if label.any():
                    top = np.argmax(label)
                    # The original builder places the matching span last.
                    # Count all ties ahead of it for a conservative lower bound.
                    rank = (scores[start:end] >= scores[start + top]).sum()
                    for k in totals:
                        totals[k] += int(rank <= k)
                    count += 1
                start = end
    print("calibrate", count, totals)

    # Use the identical V4 reranker and independently supervised V5 gate.
    x = np.concatenate([np.load(p)["x"] for p in files])
    ranker = train(x, targets, 140, 31)
    previous = json.loads((folder / "reading_profile.json").read_bytes())
    if export(ranker) != previous["ranker"]:
        raise ValueError("Feature shards do not reproduce the reference ranker")
    gx, gy, ga = _decisions(folder, model, ranker, "gate")
    weights = np.where(ga & (gy == 0), 0.4, 1.0)
    gate = lgb.train(
        dict(
            objective="binary",
            learning_rate=0.08,
            num_threads=8,
            max_depth=6,
            num_leaves=15,
            num_iterations=85,
            min_data_in_leaf=60,
            feature_fraction=0.8,
            force_col_wise=True,
            deterministic=True,
            seed=17,
            verbosity=-1,
        ),
        lgb.Dataset(gx, label=gy, weight=weights),
    )
    cx, cy, ca = _decisions(folder, model, ranker, "calibrate")
    scores = gate.predict(cx, raw_score=True, num_threads=8)
    scores[cx[:, -1] == 0] = -100
    curve = {}
    for goal in (0.80, 0.87, 0.88, 0.89, 0.90, 0.95, 0.99):
        threshold = float(np.quantile(scores[~ca], goal, method="higher"))
        passed = scores > threshold
        curve[str(goal)] = threshold
        print(goal, int(cy[passed].sum()), float(cy[passed].mean()), int(sum(~ca & passed)), flush=True)
    profile.update(gate=export(gate), cutoffs=curve)
    output.write_text(json.dumps(profile, ensure_ascii=False, separators=(",", ":")), encoding="utf8")


def _decisions(folder, screen, ranker, part):
    features = []
    labels = []
    answerable = []
    rng = np.random.default_rng(123)
    for path in sorted((folder / "features").glob(f"{part}-*.npz")):
        with np.load(path) as data:
            x = data["x"]
            y = data["y"]
            shortlist = screen.predict(np.ascontiguousarray(x[:, COLUMNS]), raw_score=True, num_threads=8)
            scores = ranker.predict(x, raw_score=True, num_threads=8)
            start = 0
            for end, can_answer in zip(data["ends"], data["possible"], strict=True):
                answerable.append(can_answer)
                if end == start:
                    features.append([0.0] * (x.shape[1] + 3))
                    labels.append(0)
                    continue
                # The cached training shards place positives last. Randomize ties
                # to prevent the ordering of the labels from becoming a signal.
                ids = rng.permutation(np.arange(start, end))
                ids = ids[np.argsort(-shortlist[ids], kind="stable")[:24]]
                best = ids[scores[ids].argmax()]
                runner = scores[ids[ids != best]].max() if len(ids) > 1 else -30
                features.append([*x[best], scores[best], scores[best] - runner, len(ids)])
                labels.append(y[best])
                start = end
    return np.asarray(features, np.float32), np.asarray(labels), np.asarray(answerable)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    main(args.folder, args.output)
