"""Optional question-grouped reranking of the existing interval pool."""

from functools import lru_cache
from importlib.resources import files

from .interval_index import IntervalIndex, IntervalReader


@lru_cache(maxsize=1)
def _competition():
    try:
        from ._intervals import Competition
    except ImportError as exc:
        raise RuntimeError(
            "CompetitionIndex requires the updated optional _intervals Rust extension"
        ) from exc
    package = files("documa.collections")
    return Competition(
        package.joinpath("interval_profile.json").read_text(encoding="utf-8"),
        package.joinpath("competition_profile.json").read_text(encoding="utf-8"),
    )


class CompetitionReader(IntervalReader):
    engine_factory = staticmethod(_competition)
    answer_kind = "competition"


class CompetitionIndex(IntervalIndex):
    """Rerank competing spans, then check evidence. Use within a CollectionStore context."""

    reader_type = CompetitionReader
