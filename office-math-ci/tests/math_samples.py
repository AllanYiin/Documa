"""Small deterministic OOXML packages for math compatibility and conversion tests."""
from __future__ import annotations

from io import BytesIO
import json
from zipfile import ZipFile, ZipInfo

BASE = "http://schemas.openxmlformats.org"
MATH = f"{BASE}/officeDocument/2006/math"
REL = f"{BASE}/officeDocument/2006/relationships"
WORD = f"{BASE}/wordprocessingml/2006/main"
DRAWING = f"{BASE}/drawingml/2006/main"
PRES = f"{BASE}/presentationml/2006/main"
SHEET = f"{BASE}/spreadsheetml/2006/main"
FRACTION = (
    '<m:oMath><m:f><m:num><m:r><m:t>x</m:t></m:r></m:num>'
    '<m:den><m:r><m:t>y</m:t></m:r></m:den></m:f></m:oMath>'
)


def package(parts):
    buf = BytesIO()
    with ZipFile(buf, "w") as archive:
        for name, xml in sorted(parts.items()):
            info = ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            info.create_system = 0
            info.external_attr = 32
            archive.writestr(info, xml.encode("utf-8"))
    return buf.getvalue()


def rels(kind, target):
    return (
        f'<Relationships xmlns="{BASE}/package/2006/relationships">'
        f'<Relationship Id="rId1" Type="{REL}/{kind}" Target="{target}"/>'
        '</Relationships>'
    )


def parts(main, mime):
    return {
        "[Content_Types].xml": (
            f'<Types xmlns="{BASE}/package/2006/content-types">'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            f'<Override PartName="/{main}" ContentType="application/vnd.openxmlformats-officedocument.{mime}.main+xml"/>'
            '</Types>'
        ),
        "_rels/.rels": rels("officeDocument", main),
    }


def word(body):
    data = parts("word/document.xml", "wordprocessingml.document")
    data["word/document.xml"] = (
        f'<w:document xmlns:w="{WORD}" xmlns:m="{MATH}">'
        f'<w:body>{body}</w:body></w:document>'
    )
    return package(data)


def slides():
    data = parts("ppt/presentation.xml", "presentationml.presentation")
    data["ppt/presentation.xml"] = (
        f'<p:presentation xmlns:p="{PRES}" xmlns:r="{REL}">'
        '<p:sldIdLst><p:sldId id="256" r:id="rId1"/></p:sldIdLst>'
        '<p:sldSz cx="9144000" cy="6858000"/></p:presentation>'
    )
    data["ppt/_rels/presentation.xml.rels"] = rels("slide", "slides/slide1.xml")
    data["ppt/slides/slide1.xml"] = (
        f'<p:sld xmlns:p="{PRES}" xmlns:a="{DRAWING}" xmlns:m="{MATH}" '
        'xmlns:a14="http://schemas.microsoft.com/office/drawing/2010/main">'
        '<p:cSld><p:spTree><p:sp><p:nvSpPr><p:cNvPr id="7" name="Equation"/>'
        '<p:cNvSpPr/><p:nvPr/></p:nvSpPr><p:spPr><a:xfrm><a:off x="12700" y="25400"/>'
        '<a:ext cx="1270000" cy="635000"/></a:xfrm></p:spPr>'
        '<p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:t>ratio=</a:t></a:r>'
        f'<a14:m>{FRACTION}</a14:m></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>'
    )
    return package(data)


def shared():
    data = parts("xl/workbook.xml", "spreadsheetml.sheet")
    data["xl/workbook.xml"] = (
        f'<workbook xmlns="{SHEET}" xmlns:r="{REL}"><sheets>'
        '<sheet name="Data" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    data["xl/_rels/workbook.xml.rels"] = rels("worksheet", "worksheets/sheet1.xml")
    data["xl/worksheets/sheet1.xml"] = (
        f'<worksheet xmlns="{SHEET}"><sheetData>'
        '<row r="1"><c r="A1"><f t="shared" ref="A1:A2" si="0">B1+$C$1+LEN("D1")</f>'
        '<v>5</v></c><c r="B1"><v>1</v></c><c r="C1"><v>2</v></c></row>'
        '<row r="2"><c r="A2"><f t="shared" si="0"/><v>7</v></c>'
        '<c r="B2"><v>3</v></c></row></sheetData></worksheet>'
    )
    return package(data)


SAMPLES = {
    "fraction.docx": lambda: word(f"<w:p><w:r><w:t>check=</w:t></w:r>{FRACTION}</w:p>"),
    "fraction.pptx": slides,
    "shared.xlsx": shared,
}


def math_size(events):
    """Measure the delta independently on decoded events, including duplicated refs."""
    def without_math(value):
        if isinstance(value, list):
            return [without_math(item) for item in value]
        if isinstance(value, dict):
            stripped = {key: without_math(item) for key, item in value.items()
                        if key not in ("office_math", "math_ids")}
            if value.get("event") == "document_start":
                stripped["warnings"] = [w for w in value["warnings"]
                                        if not w["code"].startswith(("MATH_", "MTEF_"))]
            return stripped
        return value

    def size(value):
        return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf8"))

    return size(events) - size(without_math(events))
