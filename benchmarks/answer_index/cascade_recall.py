"""Post-test span recall analysis. No modification of rankings or predictions."""

import argparse
import json
from collections import Counter
from pathlib import Path

from documa.collections._reading_features import Passage, analyze
from documa.collections.cascade_index import Shortlist, _screen
from documa.collections.reading_index import profile
from .evaluate_cascade import freeze, held_out, labels, records
from .blind import normalize, write
from .partition import sha
from .replay import guard_offline


def available(sentence, q):
    for a, b in sentence.spans:
        if a == b and (sentence.classes[a] == 4 or sentence.roots[a] in q.terms):
            continue
        if (
            (sentence.roots[a] in q.terms or sentence.roots[b] in q.terms)
            and b - a > 5
            and sentence.classes[a] not in (11, 12)
        ):
            continue
        yield a, b


def contains(s, spans, gold):
    choices = [
        (item["answer_start"], normalize(item["text"]))
        for item in gold
        if s.start <= item["answer_start"]
        and item["answer_start"] + len(item["text"]) <= s.start + len(s.text)
    ]
    if not choices:
        return False
    for a, b in spans:
        if any(
            abs(s.start + s.prefix[a] - offset) <= 5 and normalize(s.span(a, b)) == text
            for offset, text in choices
        ):
            return True
    return False


def audit(folder, name):
    docs, tasks, _ = held_out(folder, name)
    source = list(records(folder, name))
    counts = Counter()
    _, _, links, frequency, _ = profile()
    current = None
    for doc, i, j, question in tasks:
        gold = labels(name, source[i][1][j], docs[doc][0])
        if not gold:
            continue
        counts["answerable"] += 1
        q = analyze(question, links)
        if not q or not q.kind:
            counts["no_interrogative"] += 1
            continue
        if doc != current:
            passage = Passage()
            passage.add((doc, "b0", 1), docs[doc][0])
            short = Shortlist(passage, frequency, _screen(True))
            current = doc
        if not any(contains(s, s.spans, gold) for s in passage.lines):
            counts["outside_span_grammar"] += 1
        elif not any(contains(s, s.spans, gold) for _, s in passage.select(q)):
            counts["sentence_not_selected"] += 1
        elif not any(contains(s, available(s, q), gold) for _, s in passage.select(q)):
            counts["endpoint_filter"] += 1
        elif not any(contains(s, available(s, q), gold) for _, s in short.select(q)):
            counts["lost_in_shortlist"] += 1
        else:
            counts["retained"] += 1
    return dict(counts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    stamp = Path(__file__).with_name("cascade-freeze.json").read_bytes()
    if freeze(args.folder) != json.loads(stamp):
        raise RuntimeError("freeze mismatch")
    guard = guard_offline()
    report = {name: audit(args.folder, name) for name in ("quac", "nq")}
    if guard or freeze(args.folder) != json.loads(stamp):
        raise RuntimeError("validation failure")
    print(report)
    write(args.output, {"seal": sha(stamp), "counts": report, "blocked_attempts": guard})
