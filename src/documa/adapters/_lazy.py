"""Adapter classes resolved only when requested by a factory or public import."""

from __future__ import annotations

from importlib import import_module
from typing import Any


_MODULES = {
    "DocxAdapter": "docx_adapter",
    "EmailAdapter": "email_adapter",
    "HtmlAdapter": "html_adapter",
    "IpynbAdapter": "ipynb_adapter",
    "MarkdownAdapter": "markdown_adapter",
    "PptxAdapter": "pptx_adapter",
    "PyMuPDFAdapter": "pymupdf_adapter",
    "RustOfficeAdapter": "rust_office_adapter",
    "RustPdfAdapter": "rust_pdf_adapter",
}


def load_adapter_class(name: str) -> Any:
    module = _MODULES.get(name)
    if module is None:
        raise AttributeError(name)
    return getattr(import_module(f".{module}", __package__), name)
