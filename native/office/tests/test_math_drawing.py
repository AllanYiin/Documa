from io import BytesIO
from pathlib import Path
import os
import subprocess
from zipfile import ZipFile
from xml.etree import ElementTree

import pytest
import rust_office
from math_samples import MATH, FRACTION, package, rels, shared


def drawing(hidden=False):
    with ZipFile(BytesIO(shared())) as z:
        parts = {k: z.read(k).decode() for k in z.namelist()}
    parts["xl/worksheets/_rels/sheet1.xml.rels"] = rels("drawing", "../drawings/drawing1.xml")
    if hidden:
        k = "xl/worksheets/sheet1.xml"
        parts[k] = parts[k].replace('<row r="2">', '<row r="2" hidden="1">')
    shape = '<xdr:sp><xdr:txBody><a:p><a14:m>' + FRACTION + '</a14:m></a:p></xdr:txBody></xdr:sp>'
    parts["xl/drawings/drawing1.xml"] = (
        f'<xdr:wsDr xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" '
        f'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:m="{MATH}" '
        'xmlns:a14="http://schemas.microsoft.com/office/drawing/2010/main">'
        '<xdr:oneCellAnchor><xdr:from><xdr:col>0</xdr:col><xdr:row>0</xdr:row></xdr:from>'
        + shape + '</xdr:oneCellAnchor><xdr:twoCellAnchor><xdr:from><xdr:col>1</xdr:col>'
        '<xdr:row>1</xdr:row></xdr:from><xdr:to><xdr:col>4</xdr:col><xdr:row>5</xdr:row></xdr:to>'
        '<xdr:grpSp>' + shape + '</xdr:grpSp></xdr:twoCellAnchor>'
        '<xdr:absoluteAnchor><xdr:pos x="123" y="456"/>' + shape + '</xdr:absoluteAnchor></xdr:wsDr>'
    )
    return package(parts)


def items(data, **settings):
    events = list(rust_office.open(data, source_name="sheet.xlsx", math_output="both", **settings))
    return events[1]["unit"]["metadata"].get("office_math", [])


def test_drawing_anchors_order_and_locations():
    data = drawing()
    all_items = items(data)
    assert [i["order"] for i in all_items] == [1, 2, 3, 4, 5]
    assert len({i["id"] for i in all_items}) == 5
    first, second, one, two, absolute = all_items
    assert first["display"] == second["display"] == "cell"
    assert first["anchor"]["address"] == one["anchor"]["address"] == "A1"
    assert two["anchor"]["address"] == "B2"
    assert two["anchor"]["to"]["row"] == "5"
    assert len(two["anchor"]["shape_path"]) == 2
    assert "address" not in absolute["anchor"] and "row" not in absolute["anchor"]
    assert absolute["anchor"]["position_emu"] == ["123", "456"]
    for item in all_items[2:]:
        assert item["source_format"] == "omml"
        assert item["latex"] == r"\frac{x}{y}" and item["display"] == "display"
        assert ElementTree.fromstring(item["mathml"]).get("display") == "block"
    assert [i["id"] for i in items(data, cell_range="A1")] == [first["id"], one["id"]]
    assert [i["id"] for i in items(data, cell_range="B2")] == [two["id"]]
    assert not items(data, cell_range="Z1")
    assert [i["id"] for i in items(data, formula_mode="cached_value")] == [i["id"] for i in all_items[2:]]
    with pytest.raises(rust_office.OfficeError, match="PARSE_LIMIT_EXCEEDED"):
        items(data, limits={"max_math_items": 4})


def test_drawing_visibility_and_markdown(tmp_path):
    data = drawing(hidden=True)
    assert not items(data, cell_range="B2")
    assert len(items(data, cell_range="B2", include_hidden=True)) == 1
    path = tmp_path/"drawing.xlsx"
    path.write_bytes(data)
    cli = os.environ.get("OFFICE_CLI", Path(__file__).resolve().parents[1]/"target/debug"/("office-cli.exe" if os.name == "nt" else "office-cli"))
    output = subprocess.check_output([str(cli), "parse", str(path), "--math-output", "latex", "--format", "markdown"]).decode()
    assert output.count(r"\frac{x}{y}") == 2
    assert "drawing1.xml" in output
