"""Post-freeze diagnostics on previous development material, not a new blind test."""

from collections import Counter
import argparse
import json
from pathlib import Path

from documa.collections.cascade_index import ContrastReader, Shortlist, _screen
from documa.collections.interval_index import IntervalReader
from documa.core.serialization import block_from_plain_data
from .blind import SQUAD_SHA256, outcome, summary, write
from .evaluate_intervals import freeze, hit_rank, sha, guard_offline
from .evaluate_cascade import records, labels
from documa.collections._reading_features import analyze, examples


def legacy_spans(reader, doc, q):
    request = analyze(q, reader.links)
    if not request or not request.kind:
        return []
    passages = reader.docs[doc].select(request)
    data = list(examples(request, passages, reader.frequency))
    if not data:
        return []
    scores = reader.ranker.scores([row[3] for row in data])
    return [
        ("b0", s.start + s.prefix[a], s.start + s.ends[b])
        for (s, a, b, _), _score in sorted(zip(data, scores, strict=True), key=lambda pair: -pair[1])
    ]


def evaluate(sources, source):
    totals = Counter()
    outcomes = {"v5": Counter(), "v6": Counter()}
    counts = {"v5": Counter(), "v6": Counter()}
    old = ContrastReader()
    for text, qs in sources:
        block = block_from_plain_data(
            {
                "id": "b0",
                "type": "paragraph",
                "page_number": 1,
                "confidence": "high",
                "text": {"raw_text": text, "normalized_text": text},
            }
        )
        old.docs.clear()
        old.add("d", block)
        old.docs["d"] = Shortlist(old.docs["d"], old.frequency, _screen(True))
        new = IntervalReader()
        new.add("d", block)
        new.finish()
        for qa in qs:
            q = qa["question"]
            results = {v: r.find(q, ("d",), "generation") for v, r in [("v5", old), ("v6", new)]}
            targets = qa["answers"] if source == "dev" else labels(source, qa, text)
            totals["all"] += 1
            totals["answerable"] += bool(targets)
            for v, r in results.items():
                answer = r or {"status": "unknown", "citation": None, "answer": "不知道"}
                outcomes[v][outcome(answer, "d", [text], targets)] += 1
                if targets:
                    spans = legacy_spans(old, "d", q) if v == "v5" else new.inspect("d", q)
                    rank = hit_rank(text, spans, targets)
                    counts[v]["retained"] += int(rank > 0)
                    counts[v]["top24"] += int(0 < rank <= 24)
    return {
        "counts": dict(totals),
        "recall": {v: dict(c) for v, c in counts.items()},
        "prose_only": {v: summary(c) for v, c in outcomes.items()},
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    stamp = Path(__file__).with_name("interval-freeze.json").read_bytes()
    if json.loads(stamp) != freeze(args.folder):
        raise ValueError("Freeze mismatch")
    guard = guard_offline()
    dev = (args.folder.parent / "blind/dev-v2.0.json").read_bytes()
    if sha(dev) != SQUAD_SHA256:
        raise ValueError("Unexpected previous dev source")
    sources = ((p["context"], p["qas"]) for a in json.loads(dev)["data"] for p in a["paragraphs"])
    report = {"dev": evaluate(sources, "dev")}
    print("dev", report["dev"], flush=True)
    for name in ("quac", "nq"):
        report[name] = evaluate(records(args.folder.parent / "v5", name), name)
        print(name, report[name], flush=True)
    if guard or json.loads(stamp) != freeze(args.folder):
        raise RuntimeError("Validation failed")
    write(args.output, {"seal": sha(stamp), "blocked_attempts": guard, "report": report})
