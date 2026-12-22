"""Follow-up on previous public development data and predeclared conservative policy."""

import argparse
from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from documa.collections.collection_store import CollectionStore
from documa.collections.cascade_index import CascadeIndex
from .blind import SQUAD_SHA256, outcome, pack, summary, write
from .evaluate_cascade import freeze, held_out, labels, records, sha
from .replay import guard_offline


def run(folder, dataset, policies):
    if dataset == "previous_dev":
        raw = (folder.parent / "blind/dev-v2.0.json").read_bytes()
        if sha(raw) != SQUAD_SHA256:
            raise ValueError("Input changed")
        docs = {}
        tasks = []
        gold = []
        for article in json.loads(raw)["data"]:
            for p in article["paragraphs"]:
                doc = f"doc-{len(docs)}"
                docs[doc] = [p["context"]]
                tasks.extend((doc, q["question"]) for q in p["qas"])
                gold.extend(q["answers"] for q in p["qas"])
    else:
        docs, indices, _ = held_out(folder, dataset)
        source = list(records(folder, dataset))
        tasks = [(doc, q) for doc, _, _, q in indices]
        gold = [labels(dataset, source[i][1][j], docs[doc][0]) for doc, i, j, _ in indices]
    results = {}
    with TemporaryDirectory(dir=folder) as tmp:
        with CollectionStore.open(pack(Path(tmp), docs)) as store:
            for policy in policies:
                with CascadeIndex(store, policy=policy) as reader:
                    predictions = [reader.ask(q, (d,)) for d, q in tasks]
                counts = Counter(
                    outcome(answer, d, docs[d], g)
                    for (d, _), answer, g in zip(tasks, predictions, gold, strict=True)
                )
                results[policy] = summary(counts)
                print(dataset, policy, results[policy], flush=True)
    return results


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    seal = Path(__file__).with_name("cascade-freeze.json").read_bytes()
    if freeze(args.folder) != json.loads(seal):
        raise RuntimeError("Frozen version mismatch")
    guard = guard_offline()
    report = {
        "previous_dev": run(args.folder, "previous_dev", ["standard", "cautious"]),
        "quac": run(args.folder, "quac", ["cautious"]),
    }
    if guard or freeze(args.folder) != json.loads(seal):
        raise RuntimeError("Offline or source check failed")
    write(args.output, {"seal": sha(seal), "scores": report, "blocked_attempts": guard})
