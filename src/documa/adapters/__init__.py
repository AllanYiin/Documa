"""Parser adapter interfaces and implementations."""

from documa.adapters._lazy import load_adapter_class
from documa.adapters.base import AdapterSpec, ParseOptions, ParserAdapter
from documa.adapters.registry import adapter_for_source

__all__ = [
    "AdapterSpec",
    "DocxAdapter",
    "EmailAdapter",
    "HtmlAdapter",
    "IpynbAdapter",
    "MarkdownAdapter",
    "ParseOptions",
    "ParserAdapter",
    "PptxAdapter",
    "PyMuPDFAdapter",
    "RustPdfAdapter",
    "adapter_for_source",
]


def __getattr__(name: str):
    if name in __all__:
        return load_adapter_class(name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted({*globals(), *__all__})
