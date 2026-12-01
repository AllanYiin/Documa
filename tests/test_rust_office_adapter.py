from __future__ import annotations

from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from documa.adapters.base import ParseOptions
from documa.adapters.registry import (
    PythonOfficeAdapter,
    RustFirstOfficeAdapter,
    UnsupportedLegacyOfficeAdapter,
    adapter_for_source,
)
from documa.adapters.rust_office_adapter import RustOfficeAdapter
from documa.core.errors import DocumaError, DocumaErrorDetail
from documa.core.ir import DocumentIR


FIXTURE_ROOT = Path(__file__).resolve().parents[1] / "native" / "office" / "fixtures"


def _error(code: str, *, recoverable: bool = True) -> DocumaError:
    return DocumaError(
        DocumaErrorDetail(code=code, message=code, recoverable=recoverable)
    )


def test_registry_exposes_strict_office_provider_contract() -> None:
    assert isinstance(adapter_for_source("sample.docx"), RustFirstOfficeAdapter)
    assert isinstance(
        adapter_for_source("sample.xlsx", office_provider="rust"), RustOfficeAdapter
    )
    assert isinstance(
        adapter_for_source("sample.pptx", office_provider="python"), PythonOfficeAdapter
    )
    assert isinstance(adapter_for_source("sample.doc"), UnsupportedLegacyOfficeAdapter)

    with pytest.raises(DocumaError) as caught:
        adapter_for_source("sample.xlsx", office_provider="python")
    assert caught.value.detail.code == "OFFICE_PROVIDER_CAPABILITY_UNAVAILABLE"


def test_legacy_word_and_powerpoint_have_stable_error() -> None:
    for name in ("sample.doc", "sample.ppt"):
        with pytest.raises(DocumaError) as caught:
            adapter_for_source(name).parse(name)
        assert caught.value.detail.code == "LEGACY_OFFICE_NOT_SUPPORTED"
        assert caught.value.detail.recoverable is False


def test_auto_fallback_is_limited_to_binding_or_capability_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    def missing_binding(self, source, options=None):
        raise _error("RUST_OFFICE_NOT_INSTALLED")

    def python_parse(self, source, options=None):
        calls.append(str(source))
        return DocumentIR(id="doc-test", source_name=str(source), parser="docx")

    monkeypatch.setattr(RustOfficeAdapter, "parse", missing_binding)
    monkeypatch.setattr(PythonOfficeAdapter, "parse", python_parse)
    document = RustFirstOfficeAdapter().parse("sample.docx")
    assert calls == ["sample.docx"]
    assert document.metadata["office_provider"] == {
        "requested": "auto",
        "actual": "python_docx",
        "fallback": True,
        "reason_code": "RUST_OFFICE_NOT_INSTALLED",
        "reason": "RUST_OFFICE_NOT_INSTALLED",
    }


def test_auto_never_hides_corruption_with_python_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def corrupt(self, source, options=None):
        raise _error("OOXML_ZIP_CORRUPT", recoverable=True)

    def forbidden_python_parse(self, source, options=None):
        raise AssertionError("corrupt input must not fall back")

    monkeypatch.setattr(RustOfficeAdapter, "parse", corrupt)
    monkeypatch.setattr(PythonOfficeAdapter, "parse", forbidden_python_parse)
    with pytest.raises(DocumaError) as caught:
        RustFirstOfficeAdapter().parse("sample.docx")
    assert caught.value.detail.code == "OOXML_ZIP_CORRUPT"


def test_sidecar_generation_changes_with_office_provider_and_binding() -> None:
    from documa.search.sidecar import source_digest

    document = DocumentIR(
        id="doc-office",
        source_name="sample.docx",
        parser="rust_office",
        adapter_version="office-layout-v1",
        metadata={
            "office_binding_version": "0.1.0",
            "office_provider": {
                "requested": "auto",
                "actual": "rust",
                "fallback": False,
            },
        },
    )
    rust_digest = source_digest(document)
    document.metadata["office_provider"] = {
        "requested": "auto",
        "actual": "python_docx",
        "fallback": True,
    }
    assert source_digest(document) != rust_digest
    document.metadata["office_binding_version"] = "0.1.1"
    assert source_digest(document) != rust_digest


@pytest.mark.parametrize(
    ("fixture_name", "expected_kind", "expected_text"),
    [
        ("smoke.docx", "logical_flow", "策略總覽"),
        ("smoke.xls", "worksheet", "BIFF8"),
        ("smoke.xlsx", "worksheet", "流動性"),
        ("smoke.pptx", "slide", "產品路線"),
    ],
)
def test_real_rust_office_vertical_slices(
    fixture_name: str,
    expected_kind: str,
    expected_text: str,
    tmp_path: Path,
) -> None:
    try:
        __import__("rust_office")
    except ImportError:
        pytest.skip("bundled rust_office extension is not built")
    source = FIXTURE_ROOT / fixture_name
    if not source.exists():
        pytest.skip("bundled Rust Office fixtures are unavailable")

    document = RustOfficeAdapter().parse(
        source,
        ParseOptions(asset_dir=tmp_path / "assets"),
    )
    assert document.metadata["office_provider"]["actual"] == "rust"
    assert document.pages
    assert document.pages[0].metadata["source"] == expected_kind
    assert any(
        expected_text in (block.text.raw_text if block.text else "")
        for block in document.pages[0].blocks
    )

    if fixture_name.endswith(".pptx"):
        assert any(block.bbox is not None for block in document.pages[0].blocks)
        assert document.pages[0].metadata["citation_geometry"] == "visual"
    else:
        assert all(block.bbox is None for block in document.pages[0].blocks)
        assert document.pages[0].metadata["citation_geometry"] == "structural"


def test_office_02_binding_and_selection_metadata() -> None:
    pytest.importorskip("rust_office")
    document = RustOfficeAdapter().parse(
        FIXTURE_ROOT / "smoke.xlsx",
        ParseOptions(metadata={"cell_range": "A1", "sparse": True}),
    )
    assert document.metadata["office_binding_version"] == "0.2.0"
    cells = document.pages[0].blocks[0].metadata["cell_records"]
    assert [cell["address"] for cell in cells] == ["A1"]


def test_office_02_typed_error_is_not_lost_or_fallback(tmp_path: Path) -> None:
    pytest.importorskip("rust_office")
    with pytest.raises(DocumaError) as caught:
        RustFirstOfficeAdapter().parse(FIXTURE_ROOT / "xlsx-path-traversal.xlsx")
    assert caught.value.detail.code == "ZIP_PATH_TRAVERSAL"
    with pytest.raises(DocumaError) as caught:
        RustOfficeAdapter().parse(
            FIXTURE_ROOT / "smoke.docx", ParseOptions(metadata={"revision_mode": "invalid"})
        )
    assert caught.value.detail.code == "INVALID_OPTIONS"


def test_office_metadata_only_does_not_touch_asset_storage(tmp_path: Path) -> None:
    source = FIXTURE_ROOT / "pptx-image-link.pptx"
    root = tmp_path / "assets"
    adapter = RustOfficeAdapter()
    inline = adapter.parse(source, ParseOptions(asset_dir=root))
    asset = inline.metadata["office_assets"][0]
    target = root / asset["asset_ref"]
    initial = target.read_bytes()
    initial_mtime = target.stat().st_mtime_ns
    assert initial and sha256(initial).hexdigest() == asset["sha256"]

    for directory in (root, tmp_path / "unused"):
        doc = adapter.parse(
            source, ParseOptions(asset_dir=directory, metadata={"asset_mode": "metadata"})
        )
        descriptor = doc.metadata["office_assets"][0]
        assert descriptor["asset_ref"] is None
        assert descriptor["sha256"] == asset["sha256"]
        assert descriptor["size_bytes"] == len(initial)
    assert target.read_bytes() == initial
    assert target.stat().st_mtime_ns == initial_mtime
    assert not (tmp_path / "unused").exists()


def test_office_inline_asset_repairs_empty_file_and_reuses_complete_file(tmp_path: Path) -> None:
    source = FIXTURE_ROOT / "pptx-image-link.pptx"
    options = ParseOptions(asset_dir=tmp_path)
    adapter = RustOfficeAdapter()
    without_store = adapter.parse(source)
    assert without_store.metadata["office_assets"][0]["asset_ref"] is None
    asset = adapter.parse(source, options).metadata["office_assets"][0]
    target = tmp_path / asset["asset_ref"]
    initial_mtime = target.stat().st_mtime_ns
    assert adapter.parse(source, options).metadata["office_assets"][0] == asset
    assert target.stat().st_mtime_ns == initial_mtime

    target.write_bytes(b"")
    adapter.parse(source, options)
    assert sha256(target.read_bytes()).hexdigest() == asset["sha256"]

    target.write_bytes(b"different content")
    with pytest.raises(DocumaError) as caught:
        adapter.parse(source, options)
    assert caught.value.detail.context["phase"] == "publish"
    assert caught.value.detail.context["asset_id"] == asset["id"]
    assert target.read_bytes() == b"different content"


def test_office_inline_asset_checks_hash_before_creating_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import rust_office

    native_open = rust_office.open

    def incorrect_hash(source, options):
        for event in native_open(source, options):
            if event["event"] == "asset":
                event["asset"]["sha256"] = "0" * 64
            yield event

    monkeypatch.setattr(rust_office, "open", incorrect_hash)
    destination = tmp_path / "invalid"
    with pytest.raises(DocumaError) as caught:
        RustOfficeAdapter().parse(
            FIXTURE_ROOT / "pptx-image-link.pptx", ParseOptions(asset_dir=destination)
        )
    assert caught.value.detail.code == "RUST_OFFICE_LAYOUT_INVALID"
    assert caught.value.detail.context["phase"] == "verify"
    assert caught.value.detail.context["asset_id"]
    assert not destination.exists()


def test_pptx_images_follow_each_occurrence_and_unknown_geometry(tmp_path: Path) -> None:
    from pptx import Presentation
    from pptx.util import Inches

    with ZipFile(FIXTURE_ROOT / "pptx-image-link.pptx") as archive:
        media = next(name for name in archive.namelist() if name.startswith("ppt/media/"))
        contents = archive.read(media)
    deck = Presentation()
    layout = deck.slide_layouts[6]
    first = deck.slides.add_slide(layout)
    missing = first.shapes.add_picture(BytesIO(contents), Inches(1), Inches(1), Inches(1), Inches(1))
    missing._element.blipFill.blip.set(
        "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed", "rIdMissing"
    )
    second = deck.slides.add_slide(layout)
    image = second.shapes.add_picture(BytesIO(contents), Inches(2), Inches(3), Inches(2), Inches(1))
    image._element.nvPicPr.cNvPr.set("descr", "Second slide image")
    image = second.shapes.add_picture(BytesIO(contents), Inches(5), Inches(3), Inches(2), Inches(1))
    image._element.nvPicPr.cNvPr.set("descr", "Same bytes, different position")
    third = deck.slides.add_slide(layout)
    third._element.set("show", "0")
    group = third.shapes.add_group_shape()
    group.shapes.add_picture(BytesIO(contents), Inches(1), Inches(1), Inches(1), Inches(1))
    group.rotation = 30
    path = tmp_path / "office-pictures.pptx"
    deck.save(path)
    with ZipFile(path, "a") as archive:
        archive.writestr("ppt/media/unreferenced.png", contents)

    adapter = RustOfficeAdapter()
    asset_dir = tmp_path / "pictures"
    visible = adapter.parse(path, ParseOptions(asset_dir=asset_dir))
    assert [page.page_number for page in visible.pages] == [1, 2]
    assert not visible.pages[0].images
    second_images = visible.pages[1].images
    assert len(second_images) == 2
    assert [img.caption for img in second_images] == [
        "Second slide image", "Same bytes, different position",
    ]
    assert [img.bbox for img in second_images] == [(144, 216, 288, 288), (360, 216, 504, 288)]
    assert all(img.page_number == 2 for img in second_images)
    assert all(img.metadata["source_refs"] and img.metadata["citation_geometry"] == "visual" for img in second_images)
    assert len({img.id for img in second_images}) == 2
    assert len({img.asset_ref for img in second_images}) == 1
    assert (asset_dir / second_images[0].asset_ref).read_bytes() == contents
    assert len(visible.metadata["office_assets"]) == 2

    all_pages = adapter.parse(path, ParseOptions(asset_dir=asset_dir, metadata={"include_hidden": True}))
    unknown_image = all_pages.pages[2].images[0]
    assert unknown_image.asset_ref == second_images[0].asset_ref
    assert unknown_image.page_number == 3 and unknown_image.bbox is None
    assert unknown_image.metadata["citation_geometry"] == "structural"
    assert all_pages.pages[2].blocks[0].metadata["citation_geometry"] == "structural"
    no_files = adapter.parse(path, ParseOptions(asset_dir=tmp_path / "metadata", metadata={"asset_mode": "metadata"}))
    assert not (tmp_path / "metadata").exists()
    assert not any(page.images for page in no_files.pages)
    assert any(block.metadata["asset_ids"] for block in no_files.pages[1].blocks)


def test_documa_dense_office_table_uses_one_markdown_representation(tmp_path: Path) -> None:
    from openpyxl import Workbook

    from documa.exporters.markdown import MarkdownExporter
    from documa.pipeline.tables import TableNormalizationStage

    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["名稱", "數值"])
    sheet["A2"] = "合併的 | 內容"
    sheet.merge_cells("A2:B2")
    path = tmp_path / "dense.xlsx"
    workbook.save(path)
    doc = RustOfficeAdapter().parse(path)
    table = doc.tables[0]
    block = doc.pages[0].blocks[0]
    original_text = block.text.raw_text
    markdown = "| 名稱 | 數值 |\n| --- | --- |\n| 合併的 \\| 內容 |  |"
    assert markdown in MarkdownExporter().export(doc)
    stage = TableNormalizationStage()
    assert stage.run(doc).report == {"tables_created": 0, "tables_updated": 1}
    assert not stage.run(doc).changed
    assert len(doc.tables) == 1 and table.block_id == block.id
    assert table.markdown == markdown and table.rows[1] == ["合併的 | 內容", None]
    assert block.text.raw_text == original_text
    table.markdown = "Preformatted Office output"
    assert not stage.run(doc).changed
    assert "Preformatted Office output" in MarkdownExporter().export(doc)


@pytest.mark.parametrize("document_tree", [True, False])
def test_documa_sparse_office_tables_keep_cell_citations(tmp_path: Path, document_tree: bool) -> None:
    from openpyxl import Workbook

    from documa.core.ir import to_plain_data
    from documa.exporters.markdown import MarkdownExporter
    from documa.exporters.rag_json import RagJsonExporter
    from documa.interfaces.tools import cite_chunk_tool
    from documa.pipeline import run_default_pipeline
    from documa.pipeline.base import PipelineContext
    from documa.pipeline.chunking import ChunkingStage

    workbook = Workbook()
    primary = workbook.active
    primary.title = "North"
    primary["A1"] = "Repeated value"
    primary["B1"] = "Unicode 中文|slash\\\nnew line"
    primary["C1"] = "First long token " + "payload " * 20 + "Last long token"
    primary["A10"] = "hidden row"
    primary.row_dimensions[10].hidden = True
    primary["D30"] = "hidden column"
    primary.column_dimensions["D"].hidden = True
    primary["D32"] = "hidden column and out of range"
    primary["XFD1048576"] = "Far corner"
    secondary = workbook.create_sheet("South")
    secondary["A1"] = "Repeated value"
    blank = workbook.create_sheet("Empty")
    blank["A10"] = "excluded blank-sheet value"
    blank.row_dimensions[10].hidden = True
    path = tmp_path / "sparse.xlsx"
    workbook.save(path)
    doc = RustOfficeAdapter().parse(
        path, ParseOptions(metadata={"sparse": True, "batch_rows": 100, "cell_range": "A1:XFD1048576"}),
    )
    max_chars = 55
    context = PipelineContext(settings={"max_chars": max_chars, "keyword_provider": "ngram"})
    if document_tree:
        doc = run_default_pipeline(doc, context).document
    else:
        ChunkingStage().run(doc, context)
    markdown = MarkdownExporter().export(doc)
    assert "### North" in markdown and "### South" in markdown and "### Empty" in markdown
    assert "| 儲存格 | 值 |" in markdown
    assert "Unicode 中文\\|slash\\\\<br>new line" in markdown
    assert "XFD1048576 | Far corner" in markdown
    assert "excluded" not in markdown and "hidden" not in markdown
    assert all(table.rows == [] for table in doc.tables)
    assert len(markdown) < 2000

    ir = tmp_path / "office-ir.json"
    ir.write_text(json.dumps(to_plain_data(doc), ensure_ascii=False), encoding="utf-8")
    chunks = RagJsonExporter().export(doc)["chunks"]
    assert chunks
    assert all(len(chunk.text.raw_text) <= max_chars for chunk in doc.chunks)
    citations = [
        cite_chunk_tool(str(ir), chunk["id"])
        for chunk in chunks
    ]
    for chunk, citation in zip(chunks, citations, strict=True):
        assert citation["source_blocks"]
        assert citation["office_cell_refs"] == chunk["metadata"]["office_cell_refs"]
    actual = {
        (ref["worksheet"], ref["address"], ref["source_ref"])
        for citation in citations
        for ref in citation["office_cell_refs"]
    }
    assert actual == {
        (sheet, address, f"xlsx:sheet:{sheet}:cell:{address}")
        for sheet, address in [("North", "A1"), ("North", "B1"), ("North", "C1"),
                               ("North", "XFD1048576"), ("South", "A1")]
    }
    tails = [citation for citation in citations if "Last long token" in citation["excerpt"]]
    assert len(tails) == 1
    assert [ref["address"] for ref in tails[0]["office_cell_refs"]] == ["C1"]
    assert tails[0]["grounding"] == "logical"


def test_documa_legacy_sparse_ir_without_records_still_cites_block() -> None:
    from documa.interfaces.citation import cite_chunk
    from documa.pipeline.chunking import ChunkingStage

    doc = RustOfficeAdapter().parse(
        FIXTURE_ROOT / "smoke.xlsx", ParseOptions(metadata={"sparse": True, "cell_range": "A1"}),
    )
    for page in doc.pages:
        for block in page.blocks:
            block.metadata.pop("cell_records", None)
    assert ChunkingStage().run(doc).changed
    citation = cite_chunk(doc, doc.chunks[0].id)
    assert citation["source_blocks"] and "office_cell_refs" not in citation
