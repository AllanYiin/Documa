"""Post-evaluation diagnostic only. Never use this to choose production cutoffs."""

import argparse
import json
from collections import Counter
from pathlib import Path

from documa.collections._interval_terms import tokenize, query
from documa.collections.competition_index import CompetitionReader
from documa.collections.interval_index import (
    IntervalReader,
    Source,
    Passage,
    _consistent,
)
from .evaluate_competition import (
    INPUTS,
    VERSIONS,
    HERE,
    annotations,
    assess,
    freeze,
    hit_rank,
    input_records,
    normalize,
    prior,
    sha,
    guard_offline,
    write,
)


def probe(reader, passage, source, question):
    if not question.strip() or len(question) > 240 or passage is None:
        return [], None
    terms = query(question)
    if not terms:
        return [], None
    span, margin, _, all_spans = reader.engine.infer(passage, terms, True)
    spans = [("b0", *source.bounds(a, b)) for _, a, b, _, _ in all_spans]
    if not span or margin <= 0:
        return spans, None
    reader.sources["d"] = [source]
    value, citation = reader.locate("d", span)
    if not value or not _consistent(terms, value, citation):
        return spans, None
    return spans, (
        margin,
        {"answer": value, "status": "answered", "citation": citation},
    )


def audit(folder, name, old):
    readers = {"v6": IntervalReader(), "v7": CompetitionReader()}
    ranks = {k: Counter() for k in VERSIONS}
    accepted = {k: [] for k in VERSIONS}
    change = Counter()
    n = total = 0
    for text, rows in input_records(folder, name):
        if sha(normalize(text).encode()) in old[0]:
            continue
        words, offsets = tokenize(text)
        passage = Passage([words]) if words else None
        source = Source("b0", 1, text, offsets)
        for row in rows:
            q = row["question"]
            if sha(normalize(q).encode()) in old[1]:
                continue
            gold = annotations(name, text, row)
            if gold is None:
                continue
            total += 1
            pair = []
            for k, reader in readers.items():
                spans, reply = probe(reader, passage, source, q)
                if reply:
                    score, answer = reply
                    correct = assess(answer, "d", [text], gold) == "correct_answer"
                    accepted[k].append((score, correct))
                if gold:
                    pos = hit_rank(text, spans, gold)
                    pair.append(pos)
                    ranks[k]["top1"] += int(pos == 1)
                    ranks[k]["top24"] += int(0 < pos <= 24)
                    ranks[k]["rr"] += 1 / pos if pos else 0
            if gold:
                n += 1
                a, b = pair
                change[
                    "same"
                    if a == b
                    else "improved"
                    if b and (not a or b < a)
                    else "worse"
                ] += 1
    # Same coverage per source: compare the strongest already-accepted answers,
    # never selecting a threshold from the gold correctness indicators.
    limit = min(map(len, accepted.values()))
    result = {
        "questions": total,
        "answerable": n,
        "matched_count": limit,
        "rank_changes": dict(change),
    }
    for k in VERSIONS:
        selected = sorted(accepted[k], key=lambda x: -x[0])[:limit]
        result[k] = {
            **ranks[k],
            "mrr": ranks[k]["rr"] / n if n else None,
            "accepted": len(accepted[k]),
            "correct_at_matched_count": sum(ok for _, ok in selected),
        }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    guard = guard_offline()
    seal = (HERE / "competition-freeze.json").read_bytes()
    if freeze() != json.loads(seal):
        raise RuntimeError("Frozen implementation changed")
    old = prior(args.folder)
    report = {name: audit(args.folder, name, old) for name in INPUTS}
    report["squad"] = audit(args.folder, "squad", (set(), set()))
    if guard:
        raise RuntimeError("Offline guard failed")
    write(
        args.output,
        {
            "seal": sha(seal),
            "audit": sha(Path(__file__).read_bytes()),
            "blocked_attempts": guard,
            "prose_only": report,
        },
    )
