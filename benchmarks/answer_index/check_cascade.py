"""Development calibration and candidate projection parity on the existing calibration split."""

import argparse
from collections import Counter
from pathlib import Path
import json
from time import perf_counter_ns

from documa.collections.cascade_index import Shortlist, ContrastReader, _screen
from documa.collections.reading_index import EvidenceReader
from .blind import outcome, summary
from .partition import load
from .replay import compare, guard_offline


def check(folder):
    readers = {"reference": EvidenceReader(), "index": ContrastReader()}
    counts = {key: Counter() for key in readers}
    failures = Counter()
    timings = {key: [] for key in readers}
    common = {key: [] for key in readers}
    for article in load(folder, "calibrate"):
        for paragraph in article["paragraphs"]:
            text = paragraph["context"]
            ref, fast = readers.values()
            ref.docs.clear()
            ref.docs["d"].add(("d", "b0", 1), text)
            fast.docs["d"] = Shortlist(ref.docs["d"], ref.frequency, _screen(True))
            for i, qa in enumerate(paragraph["qas"]):
                results = {}
                for key in list(readers)[:: 1 if i % 2 else -1]:
                    t = perf_counter_ns()
                    r = readers[key].find(qa["question"], ("d",), "g")
                    timings[key].append((perf_counter_ns() - t) / 1e6)
                    r = r or {"status": "unknown", "answer": "不知道", "citation": None}
                    label = outcome(r, "d", [text], qa["answers"])
                    results[key] = label
                    counts[key][label] += 1
                    if key == "index" and label == "missed":
                        failures[r.get("reason", "unsupported")] += 1
                if set(results.values()) == {"correct_answer"}:
                    for key in timings:
                        common[key].append(timings[key][-1])
    return {
        "scores": {k: summary(c) for k, c in counts.items()},
        "missed": dict(failures),
        "reader_only": compare(timings),
        "both_correct": compare(common),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    guard = guard_offline()
    result = check(args.folder)
    if guard:
        raise RuntimeError("Unexpected dependency")
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
    print(result)
