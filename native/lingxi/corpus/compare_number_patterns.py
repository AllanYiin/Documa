"""Compare the archived and current LingXi tokenizers on identical assets and gold."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import statistics
import subprocess
import time


ROOT = Path(__file__).resolve().parents[1]
STATS = re.compile(r"載入 (\d+) ms; 處理 [\d.]+ MB / ([\d.]+) s")


def input_bytes(cases):
    return "".join(case["text"] + "\n" for case in cases).encode()


def score(cases, output):
    records = [json.loads(line) for line in output.splitlines()]
    if len(records) != len(cases):
        raise ValueError("CLI output length differs from the gold")
    word_tp = boundary_tp = predicted = expected = predicted_boundaries = expected_boundaries = 0
    pos_correct = pos_comparable = pos_gold = exact = 0
    for case, record in zip(cases, records):
        source = case["text"].encode()
        actual = {}
        cursor = 0
        for token in record["tokens"]:
            start, end = token["s"], token["e"]
            if cursor != start or end <= start or source[start:end] != token["w"].encode():
                raise ValueError(f"invalid token range: {token!r}")
            actual[(start, end)] = token["t"]
            cursor = end
        if cursor != len(source):
            raise ValueError(f"incomplete tokens for {case['text']!r}")
        gold = {}
        cursor = 0
        for word, pos in zip(case["words"], case["pos"], strict=True):
            end = cursor + len(word.encode())
            if source[cursor:end] != word.encode() or end <= cursor:
                raise ValueError(f"invalid gold token: {word!r}")
            gold[(cursor, end)] = pos
            cursor = end
        if cursor != len(source):
            raise ValueError(f"incomplete gold for {case['text']!r}")
        common = actual.keys() & gold.keys()
        expected += len(gold)
        predicted += len(actual)
        word_tp += len(common)
        gold_boundaries = {end for _, end in gold if end < cursor}
        actual_boundaries = {end for _, end in actual if end < cursor}
        expected_boundaries += len(gold_boundaries)
        predicted_boundaries += len(actual_boundaries)
        boundary_tp += len(gold_boundaries & actual_boundaries)
        pos_gold += sum(bool(value) for value in gold.values())
        for span in common:
            if gold[span]:
                pos_comparable += 1
                pos_correct += int(actual[span] == gold[span])
        exact += int(actual.keys() == gold.keys() and all(
            not pos or actual[span] == pos for span, pos in gold.items()
        ))
    return {
        "sentences": len(cases),
        "exact_sentences": exact,
        "word_f1": 2 * word_tp / (predicted + expected),
        "boundary_f1": 2 * boundary_tp / (predicted_boundaries + expected_boundaries),
        "pos_accuracy_on_matching_spans": pos_correct / pos_comparable,
        "gold_pos_recovery": pos_correct / pos_gold,
        "pos_matching_span_count": pos_comparable,
    }


def run(command, source, output=subprocess.PIPE):
    start = time.perf_counter()
    result = subprocess.run(command, input=source, stdout=output, stderr=subprocess.PIPE, check=True)
    elapsed = time.perf_counter() - start
    timing = STATS.search(result.stderr.decode())
    if not timing:
        raise ValueError(f"CLI did not emit processing statistics for {command}")
    return result.stdout, {
        "wall_seconds": elapsed,
        "load_ms": int(timing[1]),
        "processing_seconds": float(timing[2]),
    }


def evaluate(commands, cases, repeats, multiplier):
    source = input_bytes(cases)
    metrics = {}
    for name, command in commands.items():
        output, _ = run(command, source)
        metrics[name] = score(cases, output)
        metrics[name]["prediction_sha256"] = hashlib.sha256(output).hexdigest()
        metrics[name]["timing_runs"] = []
    larger = source * multiplier
    variants = list(commands)
    # Rotate the order to reduce warm-cache and scheduling bias.
    for iteration in range(repeats):
        start = iteration % len(variants)
        for name in variants[start:] + variants[:start]:
            _, timing = run(commands[name], larger, subprocess.DEVNULL)
            metrics[name]["timing_runs"].append(timing)
    for variant in metrics.values():
        for field in ("wall_seconds", "load_ms", "processing_seconds"):
            values = sorted(run[field] for run in variant["timing_runs"])
            variant[f"median_{field}"] = statistics.median(values)
            variant[f"p95_{field}"] = values[math.ceil(0.95 * len(values)) - 1]
    return {"timing_input_bytes": len(larger), "variants": metrics}


def read_trident(path, limit):
    cases = []
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            record = json.loads(line)
            if not record["text"] or any(character in record["text"] for character in "\r\n"):
                continue
            cases.append({
                "text": record["text"],
                "words": [entry["text"] for entry in record["tokens"]],
                "pos": [entry.get("ckip_pos") for entry in record["tokens"]],
            })
            if len(cases) == limit:
                break
    if len(cases) != limit:
        raise ValueError(f"expected {limit} comparable Trident cases, got {len(cases)}")
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", required=True, type=Path)
    parser.add_argument("--after", required=True, type=Path)
    parser.add_argument("--assets", required=True, type=Path)
    parser.add_argument("--legacy-overlay", type=Path)
    parser.add_argument("--patterns", required=True, type=Path)
    parser.add_argument("--trident-gold", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--limit", type=int, default=1400)
    parser.add_argument("--repeats", type=int, default=7)
    args = parser.parse_args()
    if args.limit < 1 or args.repeats < 3:
        parser.error("use a positive gold limit and at least three timing repetitions")
    shared = ["--assets", str(args.assets), "--format", "jsonl", "--stats"]
    if args.legacy_overlay:
        shared += ["--user-dict", str(args.legacy_overlay)]
    commands = {
        "archived": [str(args.before), *shared],
        "new_disabled": [str(args.after), *shared],
        "new_enabled": [str(args.after), *shared, "--lexicon", str(args.patterns)],
    }
    fixture = ROOT / "tests" / "golden" / "number-patterns.json"
    gold = json.loads(fixture.read_text(encoding="utf-8"))["sentences"]
    trident = read_trident(args.trident_gold, args.limit)
    report = {
        "commands": commands,
        "sha256": {
            str(path): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in [args.before, args.after, args.patterns, fixture, args.trident_gold, *sorted(args.assets.glob("*.bin"))]
        },
        "timing_repeats": args.repeats,
        "numeric_acceptance": evaluate(commands, gold, args.repeats, 500),
        "trident_ckip_reference": evaluate(commands, trident, args.repeats, 4),
    }
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(args.output)


if __name__ == "__main__":
    main()
