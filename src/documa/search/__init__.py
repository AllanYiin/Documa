"""Derived search indexes for Documa IR."""

__all__ = [
    "SEARCH_INDEX_VERSION",
    "build_search_sidecar",
    "route_sections",
    "sidecar_path",
]


def __getattr__(name: str):
    if name in __all__:
        from documa.search import sidecar

        return getattr(sidecar, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted({*globals(), *__all__})
