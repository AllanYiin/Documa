from __future__ import annotations

import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from documa.adapters.base import ParseOptions
from documa.adapters.rust_office_adapter import RustOfficeAdapter
from documa.collections.collection_store import CollectionStore, pack_collection
from documa.core.errors import DocumaError
from documa.core.serialization import document_from_plain_data
from documa.interfaces.citation import cite_chunk
from documa.interfaces.tools import (
    index_collection_tool, ingest_document_tool, search_blocks_tool, search_collection_tool,
)

OPTIONS = {"math_output": "both", "sparse": True}
CACHED = {**OPTIONS, "formula_mode": "cached_value"}
BASE = "http://schemas.openxmlformats.org"


def source(path):
    with ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        if path.suffix == ".docx":
            body = "".join(
                f"<w:p><m:oMath><m:f><m:num><m:r><m:t>{a}</m:t></m:r></m:num>"
                f"<m:den><m:r><m:t>{b}</m:t></m:r></m:den></m:f></m:oMath></w:p>"
                for a, b in [("y", "x"), ("x", "y")]
            )
            z.writestr("word/document.xml", f'<w:document xmlns:w="urn:w" xmlns:m="{BASE}/officeDocument/2006/math"><w:body>{body}</w:body></w:document>')
        else:
            z.writestr("xl/workbook.xml", '<workbook xmlns:r="urn:r"><sheets><sheet name="Data" sheetId="1" r:id="s"/></sheets></workbook>')
            z.writestr("xl/_rels/workbook.xml.rels", f'<Relationships xmlns="{BASE}/package/2006/relationships"><Relationship Id="s" Type="{BASE}/officeDocument/2006/relationships/worksheet" Target="worksheets/data.xml"/></Relationships>')
            z.writestr("xl/worksheets/data.xml", '<worksheet><sheetData><row r="5"><c r="B5"><f>AVERAGE(A1:A4)</f><v>2</v></c><c r="Z5"><f>SUM(A1:A4)</f><v>4</v></c></row></sheetData></worksheet>')
    return str(path)


def ingest(path, options=OPTIONS, **store):
    return ingest_document_tool(path, office_options=options, office_provider="rust", keyword_provider="ngram", **store)


@pytest.mark.parametrize(("name", "query", "anchor"), [
    ("math.docx", r"\frac{x}{y}", "paragraph:2"),
    ("table.xlsx", "AVERAGE(A1:A4)", "cell:B5"),
])
def test_query_and_exact_citation(tmp_path, name, query, anchor):
    path = source(tmp_path/name)
    result = ingest(path, store_dir=str(tmp_path/"collection"))
    assert result["status"] == "ok", result
    location = result["ir_path"]
    doc = document_from_plain_data(json.loads(Path(location).read_bytes()))
    found = search_blocks_tool(location, query, limit=3)
    hits = [h for h in found["results"] if query in h.get("snippet", "")]
    assert hits, found
    refs = hits[0]["office_math_refs"]
    assert len(refs) == 1 and refs[0]["source_ref"].endswith(anchor)
    matching = [c for c in doc.chunks if c.metadata.get("office_math_refs") == refs]
    assert len(matching) == 1
    citation = cite_chunk(doc, matching[0].id)
    assert citation["office_math_refs"] == refs
    if name.endswith("xlsx"):
        cell, = citation["office_cell_refs"]
        assert cell["address"] == "B5" and cell["worksheet"] == "Data"
        assert cell["source_ref"] == refs[0]["source_ref"]


@pytest.mark.parametrize("packed", [False, True])
@pytest.mark.parametrize("fail", [False, True])
def test_cached_only_rebuild_never_leaves_old_hits(tmp_path, monkeypatch, packed, fail):
    path = source(tmp_path/"table.xlsx")
    directory = tmp_path/"legacy"
    store = {"store_dir": str(directory)}
    first = ingest(path, **store)
    assert first["status"] == "ok", first
    assert ingest(path, **store)["deduplicated"]
    assert index_collection_tool(**store)["status"] == "ok"
    if packed:
        file = tmp_path/"collection.sqlite3"
        pack_collection(directory, file)
        store = {"store_path": str(file)}
    assert search_collection_tool(query="AVERAGE", **store)["results"]
    if fail:
        monkeypatch.setattr("documa.pipeline.document_processing.process_document",
                            lambda **kwargs: {"status": "error", "code": "TEST_FAILURE"})
    second = ingest(path, CACHED, **store)
    assert second["status"] == ("error" if fail else "ok"), second
    result = search_collection_tool(query="AVERAGE", **store)
    assert result["status"] == "ok" and not result["results"], result
    if not fail:
        assert first["document_id"] != second["document_id"]
        if packed:
            with CollectionStore.open(file) as collection:
                assert collection.list_documents()["document_count"] == 1
        else:
            assert ingest(path, CACHED, **store)["deduplicated"]


def test_old_binding_fails_explicitly(tmp_path, monkeypatch):
    import rust_office
    monkeypatch.setattr(rust_office, "capabilities", lambda: {})
    with pytest.raises(DocumaError) as exc:
        RustOfficeAdapter().parse(source(tmp_path/"sample.docx"), ParseOptions(metadata=OPTIONS))
    assert exc.value.detail.code == "RUST_OFFICE_MATH_UNAVAILABLE"


def test_math_never_split(tmp_path):
    path = source(tmp_path/"table.xlsx")
    result = ingest_document_tool(path, store_dir=str(tmp_path/"small"), office_options=OPTIONS,
                                  office_provider="rust", keyword_provider="ngram", max_chars=12)
    doc = json.loads(Path(result["ir_path"]).read_bytes())
    assert sum(w.get("code") == "MATH_INDEX_LIMIT" for w in doc["metadata"]["warnings"]) == 2
    assert not any(c["metadata"].get("office_math_refs") for c in doc["chunks"])


def test_xlsx_drawing_search_without_cell_formula(tmp_path):
    path = Path(source(tmp_path/"anchored.xlsx"))
    with ZipFile(path, "a") as z:
        z.writestr("xl/worksheets/_rels/data.xml.rels",
                   f'<Relationships xmlns="{BASE}/package/2006/relationships"><Relationship Id="d" Type="{BASE}/officeDocument/2006/relationships/drawing" Target="../drawings/drawing1.xml"/></Relationships>')
        z.writestr("xl/drawings/drawing1.xml",
                   f'<x:wsDr xmlns:x="urn:x" xmlns:m="{BASE}/officeDocument/2006/math">'
                   '<x:absoluteAnchor><x:pos x="123" y="456"/><x:sp><m:oMath><m:f>'
                   '<m:num><m:r><m:t>x</m:t></m:r></m:num><m:den><m:r><m:t>y</m:t></m:r></m:den>'
                   '</m:f></m:oMath></x:sp></x:absoluteAnchor></x:wsDr>')
    result = ingest(str(path), CACHED, store_dir=str(tmp_path/"collection"))
    assert result["status"] == "ok"
    hits = search_blocks_tool(result["ir_path"], r"\frac{x}{y}", limit=3)["results"]
    ref, = hits[0]["office_math_refs"]
    assert ref["anchor"]["anchor_type"] == "absoluteAnchor"
    assert "address" not in ref["anchor"] and "office_cell_refs" not in hits[0]
    assert not search_blocks_tool(result["ir_path"], "AVERAGE")["results"]


@pytest.mark.parametrize("version",[3,5])
def test_legacy_equation_citation(tmp_path, version):
    import zlib
    from base64 import b64decode

    fixtures = Path(__file__).resolve().parents[1]/"native/office/fixtures/math/ole/synthetic.json"
    sample = json.loads(fixtures.read_bytes())[f"v{version}-frac"]
    path = tmp_path/"embedded.docx"
    with ZipFile(path,"w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", f'<w:document xmlns:w="urn:w" xmlns:o="urn:o" xmlns:r="urn:r"><w:body><w:p><w:r><w:object><o:OLEObject ProgID="Equation.3" r:id="e"/></w:object></w:r></w:p></w:body></w:document>')
        z.writestr("word/_rels/document.xml.rels", f'<Relationships xmlns="{BASE}/package/2006/relationships"><Relationship Id="e" Type="{BASE}/officeDocument/2006/relationships/oleObject" Target="embeddings/e.bin"/></Relationships>')
        z.writestr("word/embeddings/e.bin", zlib.decompress(b64decode(sample["compressed"])))
    result = ingest(str(path),store_dir=str(tmp_path/"store"))
    assert result["status"]=="ok",result
    hit = search_blocks_tool(result["ir_path"],r"\frac{x}{y}",limit=3)["results"][0]
    ref, = hit["office_math_refs"]
    assert ref["anchor"]["embedded_part"]=="word/embeddings/e.bin"


@pytest.mark.parametrize("packed", [False, True])
def test_formula_delete_rebuild_and_rollback(tmp_path, packed):
    """A20. Exercise the actual index, stored citations and content-based identity."""
    from documa.interfaces.tools import delete_document_tool

    path = source(tmp_path / "ledger.xlsx")
    directory = tmp_path / "directory"
    store = {"store_dir": str(directory)}
    first = ingest(path, **store)
    assert first["status"] == "ok", first
    assert index_collection_tool(**store)["status"] == "ok"
    if packed:
        db = tmp_path / "ledger.sqlite3"
        pack_collection(directory, db)
        store = {"store_path": str(db)}

    def hits():
        response = search_collection_tool(query="AVERAGE", **store)
        assert response["status"] == "ok", response
        return response["results"]

    def inspect(result):
        if packed:
            with CollectionStore.open(db) as collection:
                raw = collection.export_ir(result["document_id"])
        else:
            raw = json.loads(Path(result["ir_path"]).read_bytes())
        return document_from_plain_data(raw)

    def verify(result):
        assert result["status"] == "ok", result
        doc = inspect(result)
        items = doc.pages[0].metadata["office_math"]
        indexed = [c for c in doc.chunks if c.metadata.get("office_math_refs")]
        assert len(items) == len(indexed) == 2
        anchors = {}
        for chunk in indexed:
            citation = cite_chunk(doc, chunk.id)
            ref, = citation["office_math_refs"]
            cell, = citation["office_cell_refs"]
            assert ref["source_ref"] == cell["source_ref"]
            assert ref["anchor"]["address"] == cell["address"]
            anchors[ref["id"]] = cell["address"]
        assert anchors == {item["id"]: item["anchor"]["address"] for item in items}
        assert set(anchors.values()) == {"B5", "Z5"}
        found = hits()
        assert {hit["document_id"] for hit in found} == {result["document_id"]}, found
        # Ranking may include ancestors. Only the formula leaf can identify a cell.
        leaf, = [hit for hit in found if "_math_" in hit["block_id"]]
        assert leaf in found[:3]
        assert leaf["block_id"].endswith(next(k for k, v in anchors.items() if v == "B5"))
        return anchors

    original = verify(first)
    assert delete_document_tool(first["document_id"], yes=True, **store)["status"] == "ok"
    assert not hits()
    rebuilt = ingest(path, **store)
    assert verify(rebuilt) == original
    disabled = ingest(path, options={"math_output": "off", "sparse": True}, **store)
    assert disabled["status"] == "ok", disabled
    doc = inspect(disabled)
    assert "office_math" not in doc.pages[0].metadata
    assert not any(c.metadata.get("office_math_refs") for c in doc.chunks)
    assert not hits()
    restored = ingest(path, **store)
    assert verify(restored) == original
    assert ingest(path, **store)["deduplicated"]
    assert verify(restored) == original


def test_bundled_office_math_api_matches_standalone():
    root = Path(__file__).resolve().parents[1]
    for name in ("__init__.py", "types.py", "math_ocr.py"):
        bundled = (root / "src/rust_office" / name).read_text(encoding="utf-8")
        native = (root / "native/office/python/rust_office" / name).read_text(encoding="utf-8")
        assert bundled == native, name
