"""Table normalization stage.

Stage 3 does not attempt full table discovery from arbitrary geometry. It
normalizes table candidates emitted by adapters or previous stages into TableIR
objects while preserving low-confidence evidence.
"""

from __future__ import annotations

from dataclasses import dataclass
from html import escape
from typing import Any

from documa.core.ir import BlockIR, BlockType, Confidence, DocumentIR, TableIR
from documa.pipeline.base import PipelineContext, PipelineStage, StageResult


def rows_to_markdown(rows: list[list[str | None]]) -> str:
    """Convert rows into a simple GitHub-flavored Markdown table."""

    if not rows:
        return ""
    width = max(len(row) for row in rows)
    normalized = [[("" if cell is None else str(cell)) for cell in row] for row in rows]
    normalized = [row + [""] * (width - len(row)) for row in normalized]
    header = normalized[0]
    separator = ["---"] * width
    body = normalized[1:] or [[""] * width]

    def render_cell(cell: str) -> str:
        return cell.replace("|", "\\|").replace("\n", "<br>")

    def render(row: list[str]) -> str:
        return "| " + " | ".join(render_cell(cell) for cell in row) + " |"

    return "\n".join([render(header), render(separator), *[render(row) for row in body]])


def office_sparse_cells(block: BlockIR) -> list[dict[str, Any]] | None:
    records = block.metadata.get("cell_records")
    if block.metadata.get("representation") != "sparse" or not isinstance(records, list):
        return None
    cells = [
        record for record in records
        if isinstance(record, dict)
        and isinstance(record.get("row"), int)
        and isinstance(record.get("column"), int)
        and isinstance(record.get("address"), str)
    ]
    return sorted(cells, key=lambda cell: (cell["row"], cell["column"]))


def office_table_markdown(block: BlockIR, table: TableIR) -> str:
    cells = office_sparse_cells(block)
    if cells is None:
        return rows_to_markdown(table.rows)
    if not cells:
        return ""

    def literal(value: Any) -> str:
        text = "" if value is None else str(value)
        return escape(text.replace("\\", "\\\\").replace("\r\n", "\n").replace("\r", "\n"))

    rows = [[literal(cell["address"]), literal(cell.get("value"))] for cell in cells]
    return rows_to_markdown([["儲存格", "值"], *rows])


@dataclass(slots=True)
class TableNormalizationStage(PipelineStage):
    """Normalize adapter-provided table candidates into TableIR."""

    name: str = "table_normalization"

    def run(self, document: DocumentIR, context: PipelineContext | None = None) -> StageResult:
        existing = {table.block_id: table for table in document.tables}
        created = 0
        updated = 0

        for page in document.pages:
            for block in page.blocks:
                table = existing.get(block.id)
                if table is not None:
                    if document.parser == "rust_office" and table.markdown is None:
                        markdown = office_table_markdown(block, table)
                        if markdown:
                            table.markdown = markdown
                            updated += 1
                    continue
                candidate_rows = block.metadata.get("table_rows")
                if not candidate_rows:
                    continue
                rows = [[None if cell is None else str(cell) for cell in row] for row in candidate_rows]
                markdown = rows_to_markdown(rows)
                table = TableIR(
                    id=f"table_{block.id}",
                    block_id=block.id,
                    rows=rows,
                    markdown=markdown,
                    confidence=Confidence.MEDIUM,
                    metadata={
                        "source": "block_metadata_table_rows",
                        "source_page": page.page_number,
                        "source_block_id": block.id,
                    },
                )
                document.tables.append(table)
                block.type = BlockType.TABLE
                block.confidence = Confidence.MEDIUM
                block.metadata["table_id"] = table.id
                existing[block.id] = table
                created += 1

        report = {"tables_created": created}
        if updated:
            report["tables_updated"] = updated
        return StageResult(
            document=document,
            stage_name=self.name,
            changed=created > 0 or updated > 0,
            report=report,
        )
