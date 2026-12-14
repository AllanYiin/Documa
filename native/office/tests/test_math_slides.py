"""PPTX equation occurrence tests using only synthetic parts."""
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import rust_office
import jsonschema
from math_samples import DRAWING, FRACTION, MATH, PRES, package, rels, slides


SLIDE = "ppt/slides/slide1.xml"


def parts():
    with ZipFile(BytesIO(slides())) as archive:
        return {name: archive.read(name).decode() for name in archive.namelist()}


def parse(data, **opts):
    events = list(rust_office.open(package(data), source_name="deck.pptx", math_output="latex", **opts))
    validator = jsonschema.Draft202012Validator(rust_office.schema())
    for event in events:
        validator.validate(event)
    return [e["unit"] for e in events if e["event"] == "unit"]


def test_shape_and_hidden_page():
    data = parts()
    unit, = parse(data)
    item, = unit["metadata"]["office_math"]
    block, = unit["blocks"]
    assert item["source_ref"] == "pptx:slide:1:shape:1"
    assert item["latex"] == r"\frac{x}{y}"
    assert item["anchor"]["block_id"] == block["id"]
    assert block["metadata"]["math_ids"] == [item["id"]]
    assert block["bbox"] == [1, 2, 101, 52]
    assert block["text"] == "ratio=xy"
    assert (item["anchor"]["start"], item["anchor"]["end"]) == (6, 8)
    data[SLIDE] = data[SLIDE].replace("<p:sld ", '<p:sld show="0" ')
    assert parse(data) == []
    assert len(parse(data, include_hidden=True)[0]["metadata"]["office_math"]) == 1


def test_group_alternate_and_notes():
    data = parts()
    notes = (f'<p:notes xmlns:m="{MATH}" xmlns:p="{PRES}" xmlns:a="{DRAWING}">'
             '<p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>note</a:t></a:r>'
             f'{FRACTION}</a:p></p:txBody></p:sp></p:spTree></p:cSld></p:notes>')
    data["ppt/notesSlides/notesSlide1.xml"] = notes
    data["ppt/slides/_rels/slide1.xml.rels"] = rels("notesSlide","../notesSlides/notesSlide1.xml")
    alternate = ('<mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006">'
                 '<mc:Choice Requires="m">'+FRACTION+'</mc:Choice><mc:Fallback>'
                 '<a:r><a:t>preview</a:t></a:r></mc:Fallback></mc:AlternateContent>')
    data[SLIDE] = (data[SLIDE].replace(FRACTION,alternate)
                   .replace("<p:sp>", "<p:grpSp><p:sp>").replace("</p:sp>", "</p:sp></p:grpSp>"))
    unit, = parse(data)
    shape, note = unit["metadata"]["office_math"]
    assert shape["id"] != note["id"]
    assert [shape["order"], note["order"]] == [1, 2]
    assert len(shape["anchor"]["shape_path"]) == 2
    assert "preview" not in unit["blocks"][0]["text"]
    assert note["source_part"] == "ppt/notesSlides/notesSlide1.xml"
    assert note["anchor"]["start"] == 4
    assert unit["blocks"][-1]["bbox"] is None
    assert unit["blocks"][-1]["metadata"]["math_ids"] == [note["id"]]


def test_table_math():
    data = parts()
    xml = data[SLIDE]
    tbl = Path(__file__).resolve().parents[1] / "fixtures/math/slides/table.xml"
    frame = tbl.read_text(encoding="utf8").replace("EQUATION", FRACTION)
    data[SLIDE] = xml[:xml.index("<p:sp>")] + frame + xml[xml.index("</p:sp>")+7:]
    unit, = parse(data)
    item, = unit["metadata"]["office_math"]
    table, = unit["tables"]
    cell, = table["metadata"]["cells"]
    assert cell["math_ids"] == [item["id"]]
    assert item["source_ref"] == cell["source_ref"]
    assert item["anchor"]["table_id"] == table["id"]
    assert item["anchor"]["row"] == item["anchor"]["column"] == 1
    assert item["latex"] == r"\frac{x}{y}"
