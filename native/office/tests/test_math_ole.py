"""Synthetic Equation Native streams. See fixtures/math/ole/README.md."""
import base64
from io import BytesIO
import json
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile
import zlib

import pytest
import rust_office
from math_samples import BASE, REL, WORD, parts, slides


SAMPLES = json.loads((Path(__file__).resolve().parents[1]/"fixtures/math/ole/synthetic.json").read_text())
EXPECTED = {
    "char": "x", "line": "xy", "frac": r"\frac{x}{y}", "root": r"\sqrt{x}",
    "sub": "x_{i}", "sup": "x^{2}", "matrix": r"\begin{matrix}a&b\\c&d\end{matrix}",
}


def embedded(name, suffix="docx", damage=None):
    sample = SAMPLES[name]
    obj = bytearray(zlib.decompress(base64.b64decode(sample["compressed"])))
    start = sample["stream_offset"]
    if damage == "truncated":
        obj = obj[:start+12]
    if damage == "size":
        obj[start+8:start+12] = b"\xff"*4
    if damage == "unknown":
        obj[start+28] = 99
    if damage == "cycle":
        sector_size = 1 << int.from_bytes(obj[30:32],"little")
        fat = (int.from_bytes(obj[76:80],"little")+1)*sector_size
        directory = int.from_bytes(obj[48:52],"little")
        obj[fat+4*directory:fat+4*directory+4] = directory.to_bytes(4,"little")
    prog = "Equation.3" if name.startswith("v3") else "Equation.DSMT4"
    if suffix == "docx":
        data = parts("word/document.xml","wordprocessingml.document")
        folder = "word"
        rp = "word/_rels/document.xml.rels"
        target = ""
        data["word/document.xml"] = (
            f'<w:document xmlns:w="{WORD}" xmlns:r="{REL}" xmlns:o="urn:schemas-microsoft-com:office:office" '
            'xmlns:v="urn:schemas-microsoft-com:vml"><w:body><w:p><w:r><w:t>before</w:t></w:r><w:r>'
            '<w:object><v:shape><v:imagedata r:id="preview"/></v:shape>'
            f'<o:OLEObject Type="Embed" ProgID="{prog}" r:id="object"/></w:object></w:r>'
            '<w:r><w:t>after</w:t></w:r></w:p></w:body></w:document>')
    else:
        with ZipFile(BytesIO(slides())) as z:
            data = {key:z.read(key).decode() for key in z.namelist()}
        folder = "ppt"
        rp = "ppt/slides/_rels/slide1.xml.rels"
        target = "../"
        xml = data["ppt/slides/slide1.xml"]
        frame = (
            f'<p:graphicFrame xmlns:r="{REL}"><p:nvGraphicFramePr><p:cNvPr id="8" name="Equation"/>'
            '</p:nvGraphicFramePr><p:xfrm><a:off x="12700" y="12700"/><a:ext cx="25400" cy="38100"/>'
            '</p:xfrm><a:graphic><a:graphicData uri="urn:ole">'
            f'<p:oleObj progId="{prog}" r:id="object"><p:embed/><p:pic><p:blipFill><a:blip r:embed="preview"/>'
            '</p:blipFill></p:pic></p:oleObj></a:graphicData></a:graphic></p:graphicFrame>')
        data["ppt/slides/slide1.xml"] = xml[:xml.index("<p:sp>")] + frame + xml[xml.index("</p:sp>")+7:]
    external = ' TargetMode="External"' if damage=="external" else ""
    data[rp] = (
        f'<Relationships xmlns="{BASE}/package/2006/relationships">'
        f'<Relationship Id="object" Type="{REL}/oleObject" Target="{target}embeddings/e.bin"{external}/>'
        f'<Relationship Id="preview" Type="{REL}/image" Target="{target}media/preview.png"/></Relationships>')
    out = BytesIO()
    with ZipFile(out,"w") as z:
        for path,xml in data.items():
            z.writestr(path,xml)
        z.writestr(folder+"/embeddings/e.bin",obj)
        z.writestr(folder+"/media/preview.png",b"synthetic-preview")
    return out.getvalue()


@pytest.mark.parametrize("name", sorted(SAMPLES))
@pytest.mark.parametrize("suffix", ["docx","pptx"])
def test_equation_native(name, suffix):
    result = list(rust_office.open(embedded(name,suffix),source_name="test."+suffix,math_output="both"))
    unit = result[1]["unit"]
    item, = unit["metadata"]["office_math"]
    assert item["status"] == "converted", item
    assert item["latex"] == EXPECTED[name.split("-")[1]]
    assert item["source_format"] == "mtef"+name[1]
    assert item["source_asset_id"] == result[2]["asset"]["id"]
    assert item["anchor"]["embedded_part"].endswith("/embeddings/e.bin")
    assert item["id"] in unit["blocks"][0]["metadata"]["math_ids"]
    ElementTree.fromstring(item["mathml"])
    if suffix=="docx":
        assert unit["blocks"][0]["text"]=="beforeafter"
        assert item["anchor"]["start"]==item["anchor"]["end"]==6


@pytest.mark.parametrize("name", ["v3-frac","v5-frac"])
@pytest.mark.parametrize("damage", ["size","truncated","unknown","cycle","external"])
def test_non_executable_recovery(name, damage):
    result = list(rust_office.open(embedded(name,damage=damage),source_name="test.docx",math_output="latex"))
    item, = result[1]["unit"]["metadata"]["office_math"]
    assert item["status"] == ("unsupported" if damage in {"unknown","external"} else "invalid")
    assert item["latex"] is None and item["source_asset_id"] == result[2]["asset"]["id"]
    assert item["codes"][0].startswith("MTEF_")
    assert result[-1]["status"]=="ok"


@pytest.mark.parametrize("version",[3,5])
def test_mtef_limit(version):
    with pytest.raises(rust_office.OfficeError,match="PARSE_LIMIT_EXCEEDED"):
        rust_office.open(embedded(f"v{version}-matrix"),source_name="m.docx",
                         math_output="latex",limits={"max_math_nodes":2})
