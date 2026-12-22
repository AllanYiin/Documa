"""Partition entire articles before fitting. No topic names or questions in the manifest."""

import hashlib
import json
from pathlib import Path

TRAIN_SHA = "68dcfbb971bd3e96d5b46c7177b16c1a4e7d4bdef19fb204502738552dede002"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def group(title):
    bucket = int(sha(("documa-reading-1|" + title.casefold()).encode())[:8], 16) % 100
    return "blind" if bucket < 16 else "calibrate" if bucket < 26 else "gate" if bucket < 40 else "fit"


def split(folder):
    raw = (folder / "train-v2.0.json").read_bytes()
    if sha(raw) != TRAIN_SHA:
        raise ValueError("Unexpected SQuAD corpus")
    parts = {key: [] for key in ("blind", "calibrate", "gate", "fit")}
    for article in json.loads(raw)["data"]:
        parts[group(article["title"])].append(article)
    manifest = {}
    for name, articles in parts.items():
        data = json.dumps(articles, ensure_ascii=False, separators=(",", ":")).encode()
        with (folder / f"{name}.json").open("xb") as f:
            f.write(data)
        manifest[name] = {"articles": len(articles), "sha256": sha(data)}
    with (folder / "parts.json").open("x", encoding="utf8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
    print(manifest)


def load(folder, name):
    data = (folder / f"{name}.json").read_bytes()
    if sha(data) != json.loads((folder / "parts.json").read_bytes())[name]["sha256"]:
        raise ValueError("Changed partition")
    articles = json.loads(data)
    if any(group(a["title"]) != name for a in articles):
        raise ValueError("Article in wrong partition")
    return articles


if __name__ == "__main__":
    import sys

    split(Path(sys.argv[1]))
