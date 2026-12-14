"""Compare against actual 0.2.0 CLI events, not future conversion expectations."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import rust_office
from math_samples import SAMPLES

DATA = Path(__file__).resolve().parents[1] / "fixtures" / "math"
MANIFEST = json.loads((DATA / "manifest.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", MANIFEST["cases"], ids=lambda case: case["name"])
def test_legacy_events(case):
    name = case["name"]
    expected = json.loads((DATA / (name + ".json")).read_text(encoding="utf-8"))
    data = SAMPLES[name]()
    assert data == SAMPLES[name]()
    for _ in range(3):
        events = list(rust_office.open(data, source_name=name))
        assert events == expected
    assert rust_office.version_info()[1] == MANIFEST["contract"]
    assert events[0]["schema_version"] == 1
    blocks = events[1]["unit"]["blocks"]
    if name.endswith(".docx"):
        assert blocks[0]["text"] == case["legacy"]["text"]
        assert [w["code"] for w in events[0]["warnings"]] == case["legacy"]["warnings"]
    elif name.endswith(".xlsx"):
        assert {
            c["address"]: c["formula"]
            for b in blocks
            for c in b["metadata"]["cell_records"]
            if c["formula"]
        } == case["legacy"]
    else:
        assert len(blocks) == 1
        assert blocks[0]["text"] == case["legacy"]["text"]
        assert blocks[0]["source_refs"]
    assert "office_math" not in events[1]["unit"]["metadata"]
