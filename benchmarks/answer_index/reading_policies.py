"""Secondary policy comparison. Uses only the frozen readers and their original thresholds."""

import argparse
import json
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from documa.collections.collection_store import CollectionStore
from documa.collections.reading_index import ReadingIndex
from .blind import SQUAD_SHA256, outcome, pack, summary, write
from .evaluate_reading import answers, freeze, previous_data, read_inputs, normalize, sha
from .replay import guard_offline


def evaluate(folder, dataset, policies):
    if dataset == "previous_dev":
        raw = (folder.parent / "blind/dev-v2.0.json").read_bytes()
        if sha(raw) != SQUAD_SHA256:
            raise ValueError("Previous evaluation source changed")
        source = [
            (a["title"], p["context"], p["qas"]) for a in json.loads(raw)["data"] for p in a["paragraphs"]
        ]
        used_text, used_q = set(), set()
    else:
        source = list(read_inputs(folder, dataset))
        used_text, used_q = previous_data(folder)
    docs = {}
    requests = []
    for i, (_, text, questions) in enumerate(source):
        if sha(normalize(text).encode()) in used_text:
            continue
        doc = f"doc-{i}"
        docs[doc] = [text]
        for j, q in enumerate(questions):
            if sha(normalize(q["question"]).encode()) not in used_q:
                requests.append((doc, i, j, q["question"]))
    result = {}
    with TemporaryDirectory(dir=folder) as tmp:
        with CollectionStore.open(pack(Path(tmp), docs)) as store:
            for policy in policies:
                with ReadingIndex(store, policy=policy) as index:
                    predictions = [index.ask(q, (doc,)) for doc, _, _, q in requests]
                counts = Counter()
                for prediction, (doc, i, j, _) in zip(predictions, requests, strict=True):
                    gold = answers(source[i][2][j], dataset, docs[doc][0])
                    counts[outcome(prediction, doc, docs[doc], gold)] += 1
                result[policy] = summary(counts)
                print(dataset, policy, result[policy], flush=True)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    lock = Path(__file__).with_name("reading-freeze.json")
    if json.loads(lock.read_bytes()) != freeze(args.folder):
        raise RuntimeError("Reader changed")
    attempts = guard_offline()
    results = {"previous_dev": evaluate(args.folder, "previous_dev", ["standard"])}
    for name in ("blind", "news"):
        results[name] = evaluate(args.folder, name, ["cautious", "coverage"])
    if attempts or json.loads(lock.read_bytes()) != freeze(args.folder):
        raise RuntimeError("Offline or freeze check failed")
    write(args.output, {"scores": results, "blocked_attempts": attempts, "freeze": sha(lock.read_bytes())})
