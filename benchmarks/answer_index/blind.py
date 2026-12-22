"""Sealed full-split SQuAD 2.0 evaluation. No training, answer feedback or vector dependencies."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import string
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from documa.collections.collection_store import CollectionStore, pack_collection
from documa.collections.answer_index import FactIndex
from .replay import guard_offline, stats

SQUAD_SHA256 = "80a5225e94905956a6446d296ca1093975c4d3b3260f1d6c8f68bc2ab77182d8"
ROOT = Path(__file__).resolve().parents[2]


def digest(data):
    return hashlib.sha256(data).hexdigest()


def source_hashes():
    package = ROOT / "src/documa/collections"
    return {
        str(p.relative_to(ROOT).as_posix()): digest(p.read_bytes())
        for p in (
            package / "answer_index.py",
            package / "_answer_rules.py",
            package / "_answer_prose.py",
            package / "_answer_revision.py",
            Path(__file__).resolve(),
            Path(__file__).with_name("replay.py"),
            Path(__file__).with_name("structured.py"),
        )
    }


def write(path, data):
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def pack(folder, documents):
    """The index sees only raw sources and opaque IDs, never question or gold metadata."""
    registry = []
    for doc, texts in documents.items():
        blocks = [
            {
                "id": f"b{i}",
                "type": "paragraph",
                "page_number": 1,
                "confidence": "high",
                "text": {"raw_text": t, "normalized_text": t},
            }
            for i, t in enumerate(texts)
        ]
        document = {
            "id": doc,
            "source_name": doc + ".txt",
            "parser": "text",
            "ir_version": "0.2",
            "pages": [{"id": "p1", "page_number": 1, "width": 0, "height": 0, "blocks": blocks}],
            "document_blocks": [
                {
                    "id": f"db_{doc}_{b['id']}",
                    "type": "paragraph",
                    "source_block_ids": [b["id"]],
                    "page_refs": [1],
                    "order_index": i,
                }
                for i, b in enumerate(blocks)
            ],
        }
        write(folder / (doc + ".json"), document)
        registry.append(
            {
                "document_id": doc,
                "ir_document_id": doc,
                "source_name": doc + ".txt",
                "ir_path": doc + ".json",
                "status": "active",
            }
        )
    write(folder / "registry.json", {"documents": registry})
    target = folder / "holdout.sqlite3"
    pack_collection(folder, target)
    return target


def normalize(text):
    text = text.lower().translate(str.maketrans("", "", string.punctuation))
    return " ".join(re.sub(r"\b(a|an|the)\b", " ", text).split())


def valid_citation(result, doc, texts):
    for key, c in result.items():
        if key.endswith("citation"):
            if not c or c["document_id"] != doc or c["page"] != 1:
                return False
            block = int(c["source_block_id"].removeprefix("b"))
            a, b = c["start_char"], c["end_char"]
            if not (
                0 <= block < len(texts)
                and 0 <= a < b <= len(texts[block])
                and texts[block][a:b] == c["quote"]
            ):
                return False
    return bool(result.get("citation"))


def predict(documents, requests, work):
    times = []
    start = perf_counter_ns()
    with TemporaryDirectory(dir=work) as folder:
        target = pack(Path(folder), documents)
        build_start = perf_counter_ns()
        with CollectionStore.open(target) as store, FactIndex(store) as index:
            ready = perf_counter_ns()
            mode = index.revision_check
            results = []
            for doc, q in requests:
                t = perf_counter_ns()
                result = index.ask(q, (doc,))
                serialized = json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                times.append((perf_counter_ns() - t) / 1e6)
                results.append(serialized)
    parsed = [json.loads(r) for r in results]
    # Container identities change when repacking the same texts.
    canonical = [{k: v for k, v in r.items() if k != "generation"} for r in parsed]
    return parsed, {
        "documents": len(documents),
        "requests": len(results),
        "check": mode,
        "pack_ms": (build_start - start) / 1e6,
        "build_ms": (ready - build_start) / 1e6,
        "independent_ms": stats(times),
        "predictions_sha256": digest(
            json.dumps(canonical, ensure_ascii=False, sort_keys=True).encode("utf8")
        ),
    }


def outcome(r, doc, texts, answers):
    if r["status"] == "error":
        return "error_answerable" if answers else "error_unknown"
    if not answers:
        if r["status"] == "unknown" and r["answer"] == "不知道" and r["citation"] is None:
            return "correct_abstain"
        return "false_answer"
    if r["status"] == "unknown":
        return "missed"
    if not valid_citation(r, doc, texts):
        return "wrong"
    citation = r["citation"]
    for answer in answers:
        start = answer["answer_start"]
        if (
            normalize(answer["text"]) == normalize(r["answer"])
            and citation["start_char"] <= start
            and start + len(answer["text"]) <= citation["end_char"]
            and r["answer"] in citation["quote"]
        ):
            return "correct_answer"
    return "wrong"


def summary(counts):
    pos = sum(counts[k] for k in ("correct_answer", "wrong", "missed", "error_answerable"))
    neg = sum(counts.values()) - pos
    answered = counts["correct_answer"] + counts["wrong"] + counts["false_answer"]
    return {
        "counts": dict(counts),
        "answerable": pos,
        "unanswerable": neg,
        "answerable_correct": counts["correct_answer"] / pos if pos else None,
        "abstention_recall": counts["correct_abstain"] / neg if neg else None,
        "answered_precision": counts["correct_answer"] / answered if answered else None,
        "overall": (counts["correct_answer"] + counts["correct_abstain"]) / (pos + neg),
    }


def run_squad(source, work):
    raw = source.read_bytes()
    if digest(raw) != SQUAD_SHA256:
        raise ValueError("Unexpected SQuAD archive")
    documents = {}
    questions = []
    ids = []
    for article in json.loads(raw)["data"]:
        for paragraph in article["paragraphs"]:
            doc = f"doc-{len(documents)}"
            documents[doc] = [paragraph["context"]]
            for q in paragraph["qas"]:
                questions.append((doc, q["question"]))
                ids.append(q["id"])
    predictions, report = predict(documents, questions, work)
    # Score once, after every answer is fixed. No inspection of plausible_answers.
    gold = {
        q["id"]: (article["title"], q["answers"])
        for article in json.loads(raw)["data"]
        for paragraph in article["paragraphs"]
        for q in paragraph["qas"]
    }
    if len(gold) != len(ids):
        raise ValueError("Duplicate or missing question IDs")
    overall = Counter()
    groups = defaultdict(Counter)
    kinds = defaultdict(Counter)
    for key, (doc, _), result in zip(ids, questions, predictions, strict=True):
        title, answers = gold[key]
        label = outcome(result, doc, documents[doc], answers)
        overall[label] += 1
        groups[title][label] += 1
        kinds[result.get("kind", result.get("reason", "error"))][label] += 1
    return {
        **report,
        "input_sha256": SQUAD_SHA256,
        "scores": summary(overall),
        "articles": {k: dict(v) for k, v in groups.items()},
        "by_route": {k: dict(v) for k, v in kinds.items()},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("seal", "squad", "structured"))
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--input", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.mode == "seal":
        write(args.manifest, source_hashes())
    else:
        hashes = json.loads(args.manifest.read_text(encoding="utf-8"))
        if hashes != source_hashes():
            raise RuntimeError("Implementation or evaluator differs from the frozen version")
        guard = guard_offline()
        if args.mode == "squad":
            report = run_squad(args.input, args.manifest.parent)
        else:
            from .structured import run_structured

            report = run_structured(args.input, args.manifest.parent)
        if guard or hashes != source_hashes():
            raise RuntimeError("Offline or source freeze check failed")
        write(args.output, {**report, "source_hashes": hashes, "blocked_attempts": guard})
        print(json.dumps(report["scores"], ensure_ascii=False))
