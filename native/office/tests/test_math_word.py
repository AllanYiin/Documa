"""A01, A02, A17: public API, location fidelity and bounded parsing."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess

import jsonschema
import pytest
import rust_office
from math_samples import FRACTION, SAMPLES, math_size, word


def parse(data, **opts):
    events = list(rust_office.open(data, source_name="fraction.docx", math_output="latex", **opts))
    validator = jsonschema.Draft202012Validator(rust_office.schema())
    for event in events:
        validator.validate(event)
    return events[0], events[1]["unit"]


def test_equation_location_and_duplicates():
    data = word(
        "<w:p><w:r><w:t>  例😀</w:t></w:r>" + FRACTION
        + "<w:r><w:t>與</w:t></w:r>" + FRACTION
        + "<w:r><w:t>。  </w:t></w:r></w:p>"
        + "<w:p><m:oMathPara>" + FRACTION + "</m:oMathPara></w:p>"
    )
    start, unit = parse(data)
    assert not start["warnings"]
    items = unit["metadata"]["office_math"]
    assert [i["latex"] for i in items] == [r"\frac{x}{y}"] * 3
    assert [i["display"] for i in items] == ["inline", "inline", "display"]
    assert [i["order"] for i in items] == [1, 2, 3]
    assert len(set(i["id"] for i in items)) == 3
    assert [b["text"] for b in unit["blocks"]] == ["例😀xy與xy。", "xy"]
    for item, offsets in zip(items, [(2, 4), (5, 7), (0, 2)]):
        a = item["anchor"]
        block = unit["blocks"][a["paragraph_index"] - 1]
        assert a["block_id"] == block["id"]
        assert (a["start"], a["end"]) == offsets
        assert block["text"][slice(*offsets)] == item["original"] == "xy"
        assert item["source_ref"] == block["source_refs"][0]
        assert item["id"] in block["metadata"]["math_ids"]
        assert item["status"] == "converted" and item["codes"] == []
        key = [start["source_hash"], "omml", "word/document.xml", item["locator"]]
        digest = hashlib.sha256(json.dumps(key, separators=(",", ":")).encode()).hexdigest()
        assert item["id"] == "math_" + digest
    assert parse(data) == (start, unit)


@pytest.mark.parametrize("name", SAMPLES)
def test_disabled_output_is_identical(name):
    data = SAMPLES[name]()
    assert list(rust_office.open(data, source_name=name, math_output="off")) == list(
        rust_office.open(data, source_name=name)
    )


@pytest.mark.parametrize("options", [
    {"math_output": "bad"}, {"math_mode": "bad"}, {"math_mode": "mathematical", "math_output": "off"},
    {"limits": {"max_math_depth": 129}}, {"limits": {"max_math_bytes": 0}},
    {"limits": {"max_math_nodes": 0}}, {"limits": {"max_math_items": 0}},
])
def test_invalid_math_options(options):
    with pytest.raises(rust_office.OfficeError, match="INVALID_OPTIONS"):
        rust_office.open(SAMPLES["fraction.docx"](), source_name="test.docx", **options)


def test_limit_boundaries():
    data = word("<w:p>" + FRACTION * 2 + "</w:p>")
    start, unit = parse(data)
    size = math_size([start, unit])
    limits = dict(max_math_items=2, max_math_nodes=8, max_math_depth=5, max_math_bytes=size)
    assert parse(data, limits=limits)[1] == unit
    for name, limit in limits.items():
        with pytest.raises(rust_office.OfficeError, match="PARSE_LIMIT_EXCEEDED"):
            rust_office.open(data, source_name="x.docx", math_output="latex",
                             limits={**limits, name: limit - 1})


def test_malformed_equation_does_not_drop_a_neighbor():
    bad = "<m:oMath><m:f><m:num><m:r><m:t>z</m:t></m:r></m:num></m:f></m:oMath>"
    start, unit = parse(word("<w:p>" + bad + FRACTION + "</w:p>"))
    invalid, good = unit["metadata"]["office_math"]
    assert invalid["original"] == "z" and invalid["status"] == "invalid"
    assert invalid["latex"] is None and invalid["effective_mode"] is None
    assert [w["code"] for w in start["warnings"]] == ["MATH_INVALID"]
    assert start["warnings"][0]["context"]["id"] == invalid["id"]
    assert good["latex"] == r"\frac{x}{y}"
    assert good["anchor"]["start"] == 1


def test_cli_matches_python_and_rejects_invalid_exports(tmp_path):
    exe = Path(os.environ.get("OFFICE_CLI", Path(__file__).resolve().parents[1] / "target" /
                              "debug" / ("office-cli.exe" if os.name == "nt" else "office-cli")))
    src = tmp_path / "fraction.docx"
    src.write_bytes(SAMPLES[src.name]())
    cmd = [str(exe), "parse", str(src), "--math-output", "latex", "--math-mode", "faithful"]
    result = subprocess.run(cmd, capture_output=True, check=True)
    assert [json.loads(s) for s in result.stdout.splitlines()] == list(
        rust_office.open(src, math_output="latex")
    )
    out = tmp_path / "invalid.csv"
    for args in [cmd + ["--format", "csv", "--output", str(out)],
                 [str(exe), "batch", str(tmp_path), "--format", "csv", "--math-output",
                  "latex", "--output-dir", str(out)]]:
        bad = subprocess.run(args, capture_output=True)
        assert bad.returncode != 0 and b"INVALID_OPTIONS" in bad.stderr
        assert not out.exists()
    assert "docx" in rust_office.capabilities()["office_math"]["hosts"]


def run(value):
    return f"<m:r><m:t>{value}</m:t></m:r>"


def test_nested_fraction_with_alternate_content():
    sample = Path(__file__).resolve().parents[1] / "fixtures/math/word/nested.xml"
    eq = sample.read_text(encoding="utf-8")
    start, unit = parse(word(
        '<w:p><mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006">'
        '<mc:Choice Requires="m">' + eq + '</mc:Choice><mc:Fallback><w:r><w:t>preview</w:t>'
        '</w:r></mc:Fallback></mc:AlternateContent></w:p>'
    ))
    assert not start["warnings"] and "preview" not in str(unit)
    item, = unit["metadata"]["office_math"]
    assert item["latex"] == r"\frac{\sqrt{x^{2}+1}}{y}"


def arg(tag, value):
    return f"<m:{tag}>{run(value)}</m:{tag}>"


@pytest.mark.parametrize(("xml","latex"), [
    ("<m:rad><m:deg/>"+arg("e","x")+"</m:rad>", r"\sqrt{x}"),
    ("<m:rad>"+arg("deg","3")+arg("e","x")+"</m:rad>",r"\sqrt[3]{x}"),
    ("<m:sSub>"+arg("e","x")+arg("sub","i")+"</m:sSub>", "x_{i}"),
    ("<m:sSup>"+arg("e","a+b")+arg("sup","2")+"</m:sSup>", "{a+b}^{2}"),
    ("<m:sSubSup>"+arg("e","x")+arg("sub","k")+arg("sup","2")+"</m:sSubSup>", "x_{k}^{2}"),
    ("<m:d>"+arg("e","a+b")+"</m:d>", r"\left(a+b\right)"),
    ("<m:func>"+arg("fName","sin")+arg("e","x")+"</m:func>", r"\sin(x)"),
    ('<m:nary><m:naryPr><m:chr m:val="∑"/></m:naryPr>'+arg("sub","i=1")
     +arg("sup","n")+arg("e","i")+"</m:nary>",r"\sum_{i=1}^{n} i"),
    ('<m:nary><m:naryPr><m:chr m:val="∫"/></m:naryPr>'+arg("sub","0")
     +arg("sup","1")+arg("e","x")+"</m:nary>",r"\int_{0}^{1} x"),
    ("<m:r><m:rPr><m:nor/></m:rPr><m:t>成本 &amp; 稅</m:t></m:r>",r"\text{成本 \& 稅}"),
])
def test_omml_structures(xml, latex):
    start, unit = parse(word("<w:p><m:oMath>"+xml+"</m:oMath></w:p>"))
    assert not start["warnings"]
    assert unit["metadata"]["office_math"][0]["latex"] == latex


def test_style_normalization_is_per_equation():
    styled = FRACTION.replace(
        "<m:r>", '<m:r><m:rPr><m:sty m:val="bi"/></m:rPr><w:rPr><w:color w:val="00AA00"/></w:rPr>'
    )
    data = word("<w:p>" + styled + FRACTION + "</w:p>")
    for output in ("latex", "both"):
        events = list(rust_office.open(data, source_name="style.docx", math_output=output))
        first, second = events[1]["unit"]["metadata"]["office_math"]
        assert first["latex"] == second["latex"] == r"\frac{x}{y}"
        assert first["mathml"] == second["mathml"]
        assert first["status"] == second["status"] == "converted"
        assert first["codes"] == ["STYLE_NORMALIZED"] and not second["codes"]
        with pytest.raises(rust_office.OfficeError, match="PARSE_LIMIT_EXCEEDED"):
            rust_office.open(data, source_name="style.docx", math_output=output,
                             limits={"max_math_bytes": math_size(events) - 1})
    assert "office_math" not in list(rust_office.open(data, source_name="style.docx"))[1]["unit"]["metadata"]


def test_revision_scope_namespaces_and_hidden_runs():
    from math_samples import MATH
    alternate = FRACTION.replace("m:", "other:").replace(
        "<other:oMath>", f'<other:oMath xmlns:other="{MATH}">')
    fake = FRACTION.replace("<m:oMath>", '<m:oMath xmlns:m="urn:other">')
    hidden = FRACTION.replace("<m:r><m:t>x", "<m:r><m:rPr/><w:rPr><w:vanish/></w:rPr><m:t>SECRET")
    data = word("<w:p><w:del>" + alternate + "</w:del><w:ins>" + FRACTION
                + "</w:ins>" + fake + hidden + "</w:p>")
    results = {}
    for mode in ("original","final","all"):
        start, unit = parse(data,revision_mode=mode)
        assert "SECRET" not in str(unit)
        items = unit["metadata"]["office_math"]
        assert items[-1]["status"] == "invalid"
        assert [w["code"] for w in start["warnings"]] == ["MATH_INVALID"]
        results[mode] = [i["id"] for i in items[:-1]]
    assert len(results["original"]) == len(results["final"]) == 1
    assert results["original"] + results["final"] == results["all"]
    assert results["original"] != results["final"]
    assert parse(data,include_hidden=True)[1]["metadata"]["office_math"][-1]["latex"] == r"\frac{SECRET}{y}"


def test_table_anchor_and_unrelated_warnings():
    body = ("<w:tbl><w:tr><w:tc><w:tbl><w:tr><w:tc><w:p>" + FRACTION +
            "</w:p></w:tc></w:tr></w:tbl></w:tc></w:tr></w:tbl>"
            "<w:p><w:object/><m:oMath><m:future><m:r><m:t>u</m:t></m:r></m:future></m:oMath></w:p>")
    start, unit = parse(word(body))
    first, other = unit["metadata"]["office_math"]
    a = first["anchor"]
    table = next(t for t in unit["tables"] if t["id"] == a["table_id"])
    assert (a["row"],a["column"]) == (1,1)
    assert table["metadata"]["cells"][0]["math_ids"] == [first["id"]]
    assert other["status"] == "unsupported" and other["original"] == "u"
    assert {w["code"] for w in start["warnings"]} == {"UNSUPPORTED_WORD_STRUCTURE","MATH_UNSUPPORTED"}


@pytest.mark.parametrize("name,tag", [
    ("header","hdr"),("footer","ftr"),("footnotes","footnote"),
    ("endnotes","endnote"),("comments","comment"),
])
def test_related_parts(name,tag):
    from math_samples import MATH, WORD, package, parts, rels
    source = parts("word/document.xml","wordprocessingml.document")
    source["word/document.xml"] = f'<w:document xmlns:w="{WORD}"><w:body/></w:document>'
    source["word/_rels/document.xml.rels"] = rels(name,name+".xml")
    body = f'<w:{tag} w:id="1"><w:p>{FRACTION}</w:p></w:{tag}>'
    if name.endswith("s"):
        body = f"<w:{name}>{body}</w:{name}>"
    source["word/"+name+".xml"] = body.replace(">",f' xmlns:m="{MATH}" xmlns:w="{WORD}">',1)
    start, unit = parse(package(source))
    assert not start["warnings"]
    item, = unit["metadata"]["office_math"]
    assert item["source_part"] == "word/"+name+".xml"
    assert item["latex"] == r"\frac{x}{y}"
