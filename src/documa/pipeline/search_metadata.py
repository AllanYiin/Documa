"""Project authoritative IR metadata once for both document search backends."""

from __future__ import annotations

from documa.core.doc_regions import infer_doc_region
from documa.core.ir import (
    BlockIR,
    Confidence,
    DocumentBlockIR,
    DocumentBlockType,
    DocumentIR,
)
from documa.core.search_filters import BlockMetadata, language_tag


_CONFIDENCE = {Confidence.LOW: 0.0, Confidence.MEDIUM: 0.5, Confidence.HIGH: 1.0}
_PDF_PARSERS = {"pymupdf", "rust_pdf"}
_NATIVE_PARSERS = {"markdown", "html", "docx", "pptx", "ipynb", "email"}
_PDF_NATIVE_REFERENCES = (
    "pymupdf:block:",
    "pymupdf:table:",
    "rust-pdf:node:",
    "rust-pdf:table:",
)


class DocumentSearchMetadata:
    def __init__(self, document: DocumentIR):
        self.parser = document.parser
        self.blocks = {block.id: block for block in document.document_blocks}
        self.sources = {
            block.id: block for page in document.pages for block in page.blocks
        }
        self.physical_pages = {
            page.page_number
            for page in document.pages
            if document.parser in _PDF_PARSERS
            and page.metadata.get("citation_geometry") != "structural"
        }
        raw_languages = document.metadata.get("languages")
        self.languages = (
            tuple(
                sorted(
                    {
                        tag
                        for value in raw_languages
                        if (tag := language_tag(value)) is not None
                    }
                )
            )
            if isinstance(raw_languages, (list, tuple))
            else ()
        )

    def _region(self, block: DocumentBlockIR) -> str:
        titles = []
        seen = {block.id}
        current = self.blocks.get(block.parent_id)
        while current is not None and current.id not in seen:
            seen.add(current.id)
            if current.title and current.type != DocumentBlockType.DOCUMENT:
                titles.append(current.title)
            current = self.blocks.get(current.parent_id)
        return infer_doc_region(
            list(reversed(titles)),
            block.title,
            block.type.value,
            source_type=str(block.metadata.get("source_block_type") or ""),
            role=str(block.metadata.get("role") or ""),
        )

    def _ocr(self, source: BlockIR) -> bool | None:
        flags = source.metadata
        origin = flags.get("origin")
        engine = flags.get("ocr_engine")
        if origin == "ocr" or (isinstance(engine, str) and engine):
            return True
        explicit = flags.get("ocr")
        if type(explicit) is bool:
            return explicit
        if isinstance(origin, str) and origin in {"native", "parser"}:
            return False
        if self.parser in _NATIVE_PARSERS and source.source_refs:
            return False
        if self.parser in _PDF_PARSERS and any(
            isinstance(ref, str) and ref.startswith(_PDF_NATIVE_REFERENCES)
            for ref in source.source_refs
        ):
            return False
        return None

    def block(self, block: DocumentBlockIR) -> BlockMetadata:
        sources = [
            self.sources.get(identifier) for identifier in block.source_block_ids
        ]
        grades = [
            _CONFIDENCE.get(source.confidence) if source else None for source in sources
        ]
        if grades:
            confidence = min(grades) if None not in grades else None
        else:
            confidence = _CONFIDENCE.get(block.confidence)
        origins = [self._ocr(source) if source else None for source in sources]
        if True in origins:
            ocr = True
        elif origins and all(value is False for value in origins):
            ocr = False
        else:
            ocr = None
        languages = self.languages or tuple(
            sorted(
                {
                    tag
                    for source in sources
                    if source
                    for span in source.spans
                    if (tag := language_tag(span.language.language)) is not None
                }
            )
        )
        return BlockMetadata(
            pages=tuple(
                page for page in block.page_refs if page in self.physical_pages
            ),
            block_type=block.type.value,
            doc_region=self._region(block),
            confidence=confidence,
            languages=languages,
            ocr=ocr,
        )
