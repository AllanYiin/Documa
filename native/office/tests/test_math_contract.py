"""A01, A17–20 cross-contract acceptance against the pre-feature Schema."""
from pathlib import Path
import json
import pytest
from jsonschema import Draft202012Validator
import rust_office

from math_samples import FRACTION, SAMPLES, math_size, word
from test_math_drawing import drawing
from test_math_ole import embedded


ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "fixtures"
OLD = Draft202012Validator(json.loads((FIX/"math/office-layout-0.2.0.schema.json").read_bytes()))
NEW = Draft202012Validator(rust_office.schema())


@pytest.mark.parametrize("name", [*SAMPLES, "xls-formula.xls", "legacy.docx", "legacy.pptx"])
def test_bidirectional_schema(name):
    if name.startswith("legacy"):
        data = embedded("v5-matrix", name.rsplit(".", 1)[1])
    elif name in SAMPLES:
        data = SAMPLES[name]()
    else:
        data = (FIX / name).read_bytes()
    baseline = list(rust_office.open(data, source_name=name))
    for event in baseline:
        OLD.validate(event)
        NEW.validate(event)
    for mode in ("faithful", "mathematical"):
        for fmt in ("latex", "both"):
            opts = dict(math_output=fmt, math_mode=mode)
            def generate():
                return list(rust_office.open(data, source_name=name, **opts))
            actual = generate()
            assert actual == generate() == generate()
            for event in actual:
                NEW.validate(event)
                OLD.validate(event)
            assert actual[0]["source_hash"] == baseline[0]["source_hash"]
            items = actual[1]["unit"]["metadata"]["office_math"]
            assert [i["order"] for i in items] == list(range(1,len(items)+1))
            assert len({i["id"] for i in items}) == len(items)
            assert all(i["latex"] and bool(i["mathml"]) == (fmt == "both") for i in items)
    assert list(rust_office.open(data, source_name=name, math_output="off")) == baseline


def test_invalid_xml_is_atomic():
    data = word("<w:p><m:oMath></w:p>")
    with pytest.raises(rust_office.OfficeError):
        rust_office.open(data, source_name="broken.docx", math_output="both")


@pytest.mark.parametrize("case", [
    *SAMPLES, "table.docx", "warning.docx", "invalid.docx", "anchor.xlsx", "xls-formula.xls",
])
def test_complete_math_byte_limit(case):
    if case in SAMPLES:
        data = SAMPLES[case]()
    elif case == "table.docx":
        data = word("<w:tbl><w:tr><w:tc><w:p>" + FRACTION * 2 + "</w:p></w:tc></w:tr></w:tbl>")
    elif case == "warning.docx":
        data = word("<w:p><w:object/><m:oMath><m:future/></m:oMath></w:p>")
    elif case == "invalid.docx":
        data = embedded("v3-frac", damage="truncated")
    elif case == "anchor.xlsx":
        data = drawing()
    else:
        data = (FIX / case).read_bytes()
    options = dict(source_name=case, math_output="both", math_mode="mathematical", batch_rows=1)
    events = list(rust_office.open(data, **options))
    limit = math_size(events)
    assert limit > sum(len(json.dumps(item, ensure_ascii=False, separators=(",", ":")).encode())
                       for event in events if event["event"] == "unit"
                       for item in event["unit"]["metadata"]["office_math"]) > 0
    assert list(rust_office.open(data, limits={"max_math_bytes": limit}, **options)) == events
    with pytest.raises(rust_office.OfficeError, match="PARSE_LIMIT_EXCEEDED"):
        rust_office.open(data, limits={"max_math_bytes": limit-1}, **options)
