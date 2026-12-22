"""Collection helpers and opt-in, local answer indexes."""

from importlib import import_module

from documa.collections.email_collection import ingest_mailbox_collection

_EXPORTS = {
    "CollectionStore": "collection_store",
    "scan_collection_literals": "passages",
    "FactIndex": "answer_index",
    "ReadingIndex": "reading_index",
    "CascadeIndex": "cascade_index",
    "IntervalIndex": "interval_index",
    "CompetitionIndex": "competition_index",
}
__all__ = ["ingest_mailbox_collection", *_EXPORTS]


def __getattr__(name: str):
    """Keep optional answer engines off the normal ingestion and search paths."""
    if name not in _EXPORTS:
        raise AttributeError(name)
    value = getattr(import_module(f".{_EXPORTS[name]}", __name__), name)
    globals()[name] = value
    return value
