import json

from documa.cli import main
from documa.core.ir import (
    BlockIR,
    BlockType,
    DocumentBlockIR,
    DocumentBlockType,
    DocumentIR,
    PageIR,
    TableIR,
    TextContent,
    to_plain_data,
)
from documa.interfaces import call_documa_tool


def _ir(tmp_path):
    disordered = {"reading_order": {"rule": "fallback_row_major"}}
    sources = [
        BlockIR("p1", BlockType.PARAGRAPH, 7, TextContent("😀 原始Ａ引文")),
        BlockIR("p2", BlockType.PARAGRAPH, 7, TextContent("另一段")),
        BlockIR("p3", BlockType.PARAGRAPH, 7, TextContent("left\nright"), metadata=disordered),
        BlockIR("p4", BlockType.PARAGRAPH, 7, TextContent("(4) where h is the thickness.")),
        BlockIR("p5", BlockType.PARAGRAPH, 7, TextContent("Equation (4) is referenced in prose.")),
        BlockIR("p6", BlockType.PARAGRAPH, 7, TextContent("R = V / I"), metadata={
            "equation": {"number": "5", "complete": True},
        }),
        BlockIR("table", BlockType.TABLE, 7, TextContent("Reference answer\nModel prediction")),
        BlockIR("mixed", BlockType.TABLE, 7, metadata={
            "table_rows": [["neighboring prose\nReference answer"]],
            "source_type": "pymupdf_table",
            "source_blocks": [{"text": "Reference answer"}],
        }),
    ]
    doc = DocumentIR(
        "demo", "report.pdf",
        pages=[PageIR("page", 7, 900, 900, blocks=sources)],
        tables=[TableIR("tab-1", "table", rows=[["Type", "Answer"], ["Reference", "Pin 7"], ["Model", "Pin 9"], ["Missing", None]])],
        document_blocks=[
            DocumentBlockIR("db_demo_multi", DocumentBlockType.PARAGRAPH, source_block_ids=["p1", "p2"], page_refs=[7]),
            DocumentBlockIR("db_demo_formula", DocumentBlockType.PARAGRAPH, source_block_ids=["p4", "p5"], page_refs=[7]),
        ],
    )
    path = tmp_path / "report.json"
    path.write_text(json.dumps(to_plain_data(doc), ensure_ascii=False), encoding="utf-8")
    return str(path)


def test_raw_quote_offsets_and_source_boundaries(tmp_path):
    path = _ir(tmp_path)
    checks = [
        {"kind": "text", "block_id": "multi", "quote": "原始Ａ引文"},
        {"kind": "text", "block_id": "multi", "source_block_id": "p1", "quote": "原始Ａ引文", "start_char": 2, "end_char": 7},
        {"kind": "text", "block_id": "p1", "quote": "原始A引文"},
        {"kind": "text", "block_id": "multi", "quote": "引文\n\n另一段"},
        {"kind": "text", "block_id": "p3", "quote": "left\nright"},
        {"kind": "text", "block_id": "p1", "quote": "lost", "start_char": 4, "end_char": 10},
    ]
    payload = call_documa_tool("documa_verify_citation_fragments", {
        "ir_path": path, "checks": checks,
    })["structuredContent"]
    rows = payload["items"]
    assert [row["state"] for row in rows] == [
        "verified", "verified", "quote_mismatch", "structure_uncertain",
        "structure_uncertain", "out_of_range",
    ]
    assert rows[0]["locator"] == {"source_block_id": "p1", "page": 7, "start_char": 2, "end_char": 7}
    assert rows[0]["locator"] == rows[1]["locator"]


def test_table_rows_formula_provenance_and_cli(tmp_path, capsys):
    checks = [
        {"kind": "table_cell", "block_id": "table", "row": 2, "column": 2, "quote": "Pin 7"},
        {"kind": "table_cell", "block_id": "table", "row": 3, "column": 2, "quote": "Pin 7"},
        {"kind": "table_cell", "block_id": "table", "row": 4, "column": 2},
        {"kind": "table_cell", "block_id": "mixed", "row": 1, "column": 1, "quote": "Reference answer"},
        {"kind": "formula", "block_id": "formula", "formula_number": "4"},
        {"kind": "formula", "block_id": "p5", "formula_number": "4"},
        {"kind": "formula", "block_id": "p6", "formula_number": "5", "quote": "R = V / I"},
    ]
    assert main(["verify-citation-fragments", _ir(tmp_path), "--checks-json", json.dumps(checks)]) == 0
    rows = json.loads(capsys.readouterr().out)["items"]
    assert [row["state"] for row in rows] == [
        "verified", "quote_mismatch", "incomplete", "structure_uncertain",
        "incomplete", "structure_unavailable", "verified",
    ]
    assert rows[0]["locator"] == {
        "source_block_id": "table", "page": 7, "table_id": "tab-1",
        "row": 2, "column": 2, "start_char": 0, "end_char": 5,
    }
    assert rows[3]["quote_in_backing_text"] is True
    assert rows[4]["locator"]["source_block_id"] == "p4"
    assert rows[4]["locator"]["formula_number"] == "4"


def test_fragment_validation_rejects_invalid_locations(tmp_path):
    payload = call_documa_tool("documa_verify_citation_fragments", {
        "ir_path": _ir(tmp_path),
        "checks": [{"kind": "table_cell", "block_id": "table", "row": True, "column": 1}],
    })["structuredContent"]
    assert payload["code"] == "CITATION_FRAGMENTS_INVALID"
