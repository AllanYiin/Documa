"""Supplementary challenge: unseen measured values with controlled bilingual templates."""

import csv
import random
from collections import Counter, defaultdict
from decimal import Decimal

from .blind import digest, predict, summary, valid_citation


def run_structured(root, work):
    files = ("iris.csv", "wine_data.csv", "linnerud_exercise.csv")
    hashes = {name: digest((root / name).read_bytes()) for name in files}
    documents = {}
    tests = []
    rng = random.Random(398715)

    def ask(q, answer, required=()):
        tests.append((domain, doc, q, answer, required))

    for domain in files:
        lines = (root / domain).read_text(encoding="utf-8-sig").splitlines()[1:]
        rows = list(csv.reader(lines)) if domain != "linnerud_exercise.csv" else [s.split() for s in lines]
        for row in rng.sample(rows, 20):
            doc = f"doc-{len(documents)}"
            if domain == "iris.csv":
                a, b = row[0], row[2]
                documents[doc] = [
                    "萼片長度（sepal length）",
                    "where SL is the sepal length.",
                    f"SL = {a} cm",
                    "花瓣長度（petal length）",
                    f"petal length: {b} cm",
                ]
                ask("請提供萼片長度", a + " cm", (0, 1, 2))
                ask("花瓣長度換算成 mm 是多少？", f"{Decimal(b) * 10:g} mm".replace(".0 mm", " mm"), (3, 4))
                ask(
                    "萼片長度和花瓣長度相差多少？",
                    f"{abs(Decimal(a) - Decimal(b)).normalize():f} cm",
                    (0, 1, 2, 3, 4),
                )
                ask("How long is the petal length?", b + " cm", (4,))
                ask("萼片寬度是多少？", None)
                ask("花瓣長度是否小於 5 g？", None)
            elif domain == "wine_data.csv":
                a, b = row[1], row[2]
                documents[doc] = [
                    "酒精含量（alcohol）",
                    f"alcohol = {a} %",
                    "Term: malic acid (蘋果酸)",
                    f"malic acid: {b}",
                ]
                ask("酒精含量的值是多少？", a + " %", (0, 1))
                ask("Is the alcohol above 13 %?", "是" if Decimal(a) > 13 else "否", (1,))
                ask("蘋果酸為多少？", b, (2, 3))
                ask("Could you give the alcohol percentage?", a + " %", (1,))
                ask("What is the residual sugar?", None)
                ask("酒精含量是否低於 13 mL？", None)
            else:
                a, b, c = row[:3]
                documents[doc] = [
                    "引體向上（chins）",
                    "仰臥起坐（situps）",
                    "跳躍（jumps）",
                    f"chins = {a}",
                    f"situps = {b}",
                    f"jumps = {c}",
                ]
                ask("引體向上是多少？", a, (0, 3))
                ask("仰臥起坐是否至少 150？", "是" if int(b) >= 150 else "否", (1, 4))
                ask("Report jumps", c, (5,))
                ask("How many jumps were recorded?", c, (5,))
                ask("What is the average number of jumps?", None)
                ask("跑步距離為多少？", None)
    rng.shuffle(tests)
    predictions, report = predict(documents, [(doc, q) for _, doc, q, _, _ in tests], work)
    counts = Counter()
    groups = defaultdict(Counter)
    for (domain, doc, _, expected, required), r in zip(tests, predictions, strict=True):
        if r["status"] == "error":
            label = "error_unknown" if expected is None else "error_answerable"
        elif expected is None:
            label = (
                "correct_abstain" if r["status"] == "unknown" and r["answer"] == "不知道" else "false_answer"
            )
        elif r["status"] == "unknown":
            label = "missed"
        else:
            cited = {int(v["source_block_id"][1:]) for k, v in r.items() if k.endswith("citation")}
            ok = r["answer"] == expected and valid_citation(r, doc, documents[doc]) and set(required) <= cited
            label = "correct_answer" if ok else "wrong"
        counts[label] += 1
        groups[domain][label] += 1
    return {
        **report,
        "inputs": hashes,
        "scores": summary(counts),
        "domains": {k: dict(v) for k, v in groups.items()},
    }
