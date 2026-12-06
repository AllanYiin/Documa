"""Verify exact citation fragments against parser-neutral document evidence."""

from __future__ import annotations

import re
from time import perf_counter
from typing import Any

from documa.core.ir import BlockIR, BlockType, DocumentIR, TableIR
from documa.interfaces.citation import _page_citations, _resolve_block
from documa.pipeline.page_refs import page_citation_metadata


def _validated_checks(checks: Any) -> list[dict[str, Any]]:
    if not isinstance(checks, list) or not 1 <= len(checks) <= 30:
        raise ValueError("Provide 1 to 30 fragment checks.")
    selectors = {
        "text": {"start_char", "end_char"},
        "table_cell": {"row", "column"},
        "formula": {"formula_number"},
    }
    common = {"kind", "block_id", "source_block_id", "quote"}
    validated = []
    for item in checks:
        if not isinstance(item, dict) or item.get("kind") not in ("text", "table_cell", "formula"):
            raise ValueError("Each check needs kind text, table_cell, or formula.")
        kind = item["kind"]
        if item.keys() - common - selectors[kind]:
            raise ValueError("A check contains fields outside its selected kind.")
        item = {key: value for key, value in item.items() if value is not None}
        for field, limit in (("block_id", 300), ("source_block_id", 300), ("quote", 600)):
            if field in item or field == "block_id" or (field == "quote" and kind == "text"):
                value = item.get(field)
                if not isinstance(value, str) or not value.strip() or len(value) > limit:
                    raise ValueError(f"{field} must be a non-empty string of at most {limit} characters.")
        if kind == "text" and ("start_char" in item or "end_char" in item):
            start, end = item.get("start_char"), item.get("end_char")
            if type(start) is not int or type(end) is not int or not 0 <= start < end:
                raise ValueError("Provide both offsets, with 0 <= start_char < end_char.")
        if kind == "table_cell" and any(
            type(item.get(field)) is not int or item[field] < 1 for field in ("row", "column")
        ):
            raise ValueError("Table row and column must be positive, 1-based integers.")
        if kind == "formula":
            number = item.get("formula_number")
            if (
                not isinstance(number, str) or len(number) > 24
                or not re.fullmatch(r"[A-Za-z]?\d+(?:[.-]\d+)*[A-Za-z]?", number, re.ASCII)
            ):
                raise ValueError("Use a formula number such as 4, 2.4, or A4 without parentheses.")
        validated.append(item)
    return validated


def _result(state: str, source: BlockIR, **fields: Any) -> dict[str, Any]:
    return {
        "state": state,
        "locator": {"source_block_id": source.id, "page": source.page_number, **fields},
    }


def _text(item: dict[str, Any], sources: list[BlockIR]) -> dict[str, Any]:
    quote = item["quote"]
    if "start_char" in item and len(sources) != 1:
        return {"state": "ambiguous", "reason": "select_one_source_block_for_offsets"}
    found = None
    for source in sources:
        raw = source.text.raw_text if source.text else ""
        if "start_char" in item:
            start, end = item["start_char"], item["end_char"]
            if end > len(raw):
                return _result("out_of_range", source, start_char=start, end_char=end)
            if raw[start:end] != quote:
                return _result("quote_mismatch", source, start_char=start, end_char=end)
        else:
            start = raw.find(quote)
            if start == -1:
                continue
            end = start + len(quote)
            if found is not None or raw.find(quote, start + 1) != -1:
                return {"state": "ambiguous", "reason": "quote_occurs_more_than_once"}
        found = _result("verified", source, start_char=start, end_char=end)
        reading_order = source.metadata.get("reading_order")
        if (
            "\n" in quote and isinstance(reading_order, dict)
            and reading_order.get("rule") == "fallback_row_major"
        ):
            found.update(state="structure_uncertain", reason="reading_order_fallback")
    if found is None and len(sources) > 1:
        # Block assembly can join separate lines/columns with inserted whitespace.
        raw_blocks = [source.text.raw_text if source.text else "" for source in sources]
        if quote in "\n\n".join(raw_blocks):
            return {"state": "structure_uncertain", "reason": "quote_crosses_source_blocks"}
    return found if found is not None else {"state": "quote_mismatch"}


def _table_cell(
    item: dict[str, Any], sources: list[BlockIR], tables: dict[str, TableIR]
) -> dict[str, Any]:
    candidates = [source for source in sources if source.type == BlockType.TABLE or source.id in tables]
    if len(candidates) > 1:
        return {"state": "ambiguous", "reason": "select_one_table_source_block"}
    if not candidates:
        return {"state": "structure_unavailable", "reason": "table_rows_unavailable"}
    source = candidates[0]
    row, column = item["row"], item["column"]
    table = tables.get(source.id)
    rows = (table.rows if table else None) or source.metadata.get("table_rows")
    locator = {"row": row, "column": column}
    table_id = table.id if table else source.metadata.get("table_id")
    if isinstance(table_id, str):
        locator["table_id"] = table_id
    if not isinstance(rows, list) or not rows:
        return _result("structure_unavailable", source, **locator)
    if row > len(rows):
        return _result("out_of_range", source, **locator)
    if not isinstance(rows[row - 1], list):
        return _result("structure_unavailable", source, **locator)
    if column > len(rows[row - 1]):
        return _result("out_of_range", source, **locator)
    if row == 1 and source.metadata.get("synthetic_header"):
        return {**_result("structure_uncertain", source, **locator), "reason": "synthetic_header"}
    raw = rows[row - 1][column - 1]
    if not isinstance(raw, str) or not raw.strip():
        return _result("incomplete", source, **locator)
    quote = item.get("quote")
    if quote is not None:
        start = raw.find(quote)
        if start == -1:
            return _result("quote_mismatch", source, **locator)
        if raw.find(quote, start + 1) != -1:
            return _result("ambiguous", source, **locator)
        result = _result("verified", source, **locator, start_char=start, end_char=start + len(quote))
    else:
        result = {
            **_result("located", source, **locator),
            "cell_preview": raw[:600], "truncated": len(raw) > 600,
        }

    # PyMuPDF may assign neighboring column text to a detected cell. Check
    # retained backing text when present. Ignore whitespace here only, since
    # the two extraction paths break lines differently.
    source_blocks = source.metadata.get("source_blocks")
    if source.metadata.get("source_type") in ("pymupdf_table", "pymupdf_borderless_table") and isinstance(source_blocks, list):
        backing = "".join(
            "".join(block["text"].split())
            for block in source_blocks
            if isinstance(block, dict) and isinstance(block.get("text"), str)
        )
        if backing and "".join(raw.split()) not in backing:
            result.update(state="structure_uncertain", reason="cell_disagrees_with_source_blocks")
            if quote is not None:
                result["quote_in_backing_text"] = "".join(quote.split()) in backing
    return result


def _formula(item: dict[str, Any], sources: list[BlockIR]) -> dict[str, Any]:
    number = item["formula_number"]
    label = r"\(" + re.escape(number) + r"\)"
    # Match a numbered display boundary, including '(4) where …', but ignore
    # prose references such as 'Equation (4) is then minimized'.
    anchor = re.compile(r"^[^\S\n]*(?P<leading>" + label + r")(?=\s|[.,;:]|$)|^[^\n]*=[^\n]*?(?P<trailing>" + label + r")[^\S\n]*$", re.MULTILINE)
    matches = []
    for source in sources:
        equation = source.metadata.get("equation")
        if isinstance(equation, dict) and equation.get("number") == number:
            if equation.get("complete") is True and source.text and source.text.raw_text.strip():
                quote = item.get("quote")
                checked = _text({"quote": quote}, [source]) if quote is not None else _result("located", source)
                checked.setdefault("locator", {"source_block_id": source.id, "page": source.page_number})
                checked["locator"]["formula_number"] = number
                matches.append(checked)
            else:
                matches.append(_result("incomplete", source, formula_number=number))
            continue
        raw = source.text.raw_text if source.text else ""
        for match in anchor.finditer(raw):
            start, end = match.span(match.lastgroup)
            matches.append({
                **_result("incomplete", source, formula_number=number, start_char=start, end_char=end),
                "reason": "only_formula_label_located",
            })
    if len(matches) > 1:
        return {"state": "ambiguous", "reason": "multiple_formula_anchors"}
    return matches[0] if matches else {"state": "structure_unavailable", "reason": "formula_anchor_missing"}


def check_fragments(document: DocumentIR, checks: Any) -> dict[str, Any]:
    started = perf_counter()
    try:
        checks = _validated_checks(checks)
    except ValueError as exc:
        return {"status": "error", "code": "CITATION_FRAGMENTS_INVALID", "message": str(exc)}
    page_blocks = {block.id: block for page in document.pages for block in page.blocks}
    tables = {table.block_id: table for table in document.tables}
    page_citations = _page_citations(document)
    items = []
    for check in checks:
        block_id, kind = check["block_id"], check["kind"]
        resolved = _resolve_block(document, block_id)
        if resolved is None:
            result = {"state": "missing_block"}
        else:
            scope, block = resolved
            source_ids = block.source_block_ids if scope == "document_block" else [block[1].id]
            selected = check.get("source_block_id")
            sources = [
                page_blocks[source_id] for source_id in dict.fromkeys(source_ids)
                if source_id in page_blocks and (selected is None or selected == source_id)
            ]
            if not sources:
                result = {"state": "structure_unavailable", "reason": "source_block_unavailable"}
            elif kind == "text":
                result = _text(check, sources)
            elif kind == "table_cell":
                result = _table_cell(check, sources, tables)
            else:
                result = _formula(check, sources)
        locator = result.get("locator")
        if locator:
            result["citation"] = page_citation_metadata([locator["page"]], page_citations)
        items.append({"block_id": block_id, "kind": kind, **result})
    return {"status": "ok", "items": items, "elapsed_ms": round((perf_counter() - started) * 1000, 3)}
