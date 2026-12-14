"""Populate local fuzz corpora from redistributable synthetic cases only."""
from pathlib import Path
import base64
import json
import zlib

ROOT = Path(__file__).resolve().parents[1]


def seed(name, key, data):
    directory = ROOT / "fuzz" / "corpus" / ("math_" + name)
    directory.mkdir(exist_ok=True, parents=True)
    (directory / key).write_bytes(data)


if __name__ == "__main__":
    cases = ROOT / "fixtures" / "math"
    seed("omml", "nested", (cases / "word" / "nested.xml").read_bytes())
    for i, (source, _) in enumerate(json.loads((cases / "excel" / "faithful.json").read_bytes())):
        seed("excel", str(i), source.encode())
    for key, obj in json.loads((cases / "ole" / "synthetic.json").read_bytes()).items():
        seed("mtef", key, zlib.decompress(base64.b64decode(obj["compressed"])))
