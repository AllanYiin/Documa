"""Explicitly enabled candidate retrievers, without document body or citation access."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from importlib.metadata import distribution
from itertools import islice
from queue import Empty, Queue
from threading import BoundedSemaphore, RLock, Thread
from typing import Any, Callable, Iterable, Protocol

from documa.core.search_filters import SearchFilters


CANDIDATE_LIMIT = 100
RETRIEVER_TIMEOUT_SECONDS = 1.0
_LOCAL_E5_STARTUP_SECONDS = 5.0
RRF_K = 60


@dataclass(frozen=True, slots=True)
class RetrievalRequest:
    query: str
    collection_id: str
    generation: str
    document_ids: tuple[str, ...]
    limit: int = CANDIDATE_LIMIT


@dataclass(frozen=True, slots=True)
class RetrievalCandidate:
    document_id: str
    block_id: str
    generation: str
    source_id: str


class Retriever(Protocol):
    def retrieve(self, request: RetrievalRequest) -> Iterable[RetrievalCandidate]:
        """Return ranked references. Documa checks and reads the referenced evidence."""


class FilteredLocalRetriever:
    """Local implementation that can apply Documa predicates before ranking."""

    def retrieve_filtered(
        self, request: RetrievalRequest, filters: SearchFilters | None,
    ) -> Iterable[RetrievalCandidate]:
        raise NotImplementedError


class RetrieverUnavailable(RuntimeError):
    """The local retriever cannot serve the requested snapshot."""


_CONFIG = "DOCUMA_RETRIEVERS"
_GROUP = "documa.retrievers"
_LOCK = RLock()
_REGISTRY: dict[str, Retriever] = {}
_LOADED: dict[str, tuple[dict[str, Any], Retriever]] = {}
_WORKERS = BoundedSemaphore(4)


def register_retriever(
    name: str,
    provider: Retriever,
    *,
    external: bool,
    allow_external_data: bool = False,
) -> None:
    """Register a provider from a trusted host process."""
    if (
        not isinstance(name, str)
        or not name.strip()
        or not callable(getattr(provider, "retrieve", None))
    ):
        raise ValueError("Provide a retriever name and a retrieve method.")
    if (
        type(external) is not bool
        or type(allow_external_data) is not bool
        or (external and not allow_external_data)
    ):
        raise ValueError(
            "An external retriever requires explicit permission to receive the query and scope."
        )
    with _LOCK:
        _REGISTRY[name] = provider


def unregister_retriever(name: str) -> bool:
    with _LOCK:
        return _REGISTRY.pop(name, None) is not None


def _configured_provider(name: str, config: dict[str, Any]) -> Retriever:
    if (
        config.keys()
        != {"distribution", "entry_point", "external", "allow_external_data"}
        or any(
            not isinstance(config[key], str) or not config[key]
            for key in ("distribution", "entry_point")
        )
        or type(config["external"]) is not bool
        or type(config["allow_external_data"]) is not bool
        or (config["external"] and not config["allow_external_data"])
    ):
        raise ValueError("Invalid or unauthorized retriever configuration.")
    prior = _LOADED.get(name)
    if prior and prior[0] == config:
        return prior[1]
    entries = [
        entry
        for entry in distribution(config["distribution"]).entry_points
        if entry.group == _GROUP and entry.name == config["entry_point"]
    ]
    if len(entries) != 1:
        raise ValueError("Expected one approved retriever entry point.")
    provider = entries[0].load()()
    if not callable(getattr(provider, "retrieve", None)):
        raise ValueError(
            "The retriever factory must return a provider with a retrieve method."
        )
    _LOADED[name] = (config, provider)
    return provider


def _provider(name: str) -> Retriever | None:
    with _LOCK:
        loaded = _REGISTRY.get(name)
        if loaded is not None:
            return loaded
    configuration = json.loads(os.environ.get(_CONFIG) or "{}")
    if not isinstance(configuration, dict):
        raise ValueError(
            "The retriever configuration must be an object keyed by provider name."
        )
    selected = configuration.get(name)
    if selected is None:
        return None
    if not isinstance(selected, dict):
        raise ValueError("Expected an approved retriever configuration object.")
    with _LOCK:
        return _configured_provider(name, selected)


def _request_timeout(name: str) -> float:
    if not _LOCK.acquire(blocking=False):
        return RETRIEVER_TIMEOUT_SECONDS
    try:
        if name in _REGISTRY or name in _LOADED:
            return RETRIEVER_TIMEOUT_SECONDS
    finally:
        _LOCK.release()
    try:
        configuration = json.loads(os.environ.get(_CONFIG) or "{}")
        selected = configuration.get(name) if isinstance(configuration, dict) else None
    except ValueError:
        return RETRIEVER_TIMEOUT_SECONDS
    # Loading local ONNX weights can exceed the ordinary provider timeout.
    # The allowance is only for the cold, explicitly selected built-in entry point.
    if (
        isinstance(selected, dict) and selected.get("distribution") == "documa"
        and selected.get("entry_point") == "local-e5" and selected.get("external") is False
    ):
        return max(_LOCAL_E5_STARTUP_SECONDS, RETRIEVER_TIMEOUT_SECONDS)
    return RETRIEVER_TIMEOUT_SECONDS


def request_candidates(
    name: str, request: RetrievalRequest, *, filters: SearchFilters | None = None,
    inspect_provider: Callable[[Retriever], None] | None = None,
) -> tuple[list[RetrievalCandidate], str | None]:
    """Bound candidate observation and preserve the caller's deadline on a stuck provider."""
    if not _WORKERS.acquire(blocking=False):
        return [], "retriever_busy"
    timeout = _request_timeout(name)
    completed: Queue[tuple[list[RetrievalCandidate], str | None]] = Queue(maxsize=1)

    def run() -> None:
        try:
            provider = _provider(name)
            if provider is None:
                completed.put(([], "retriever_unavailable"))
                return
            if inspect_provider is not None:
                inspect_provider(provider)
            ranked = (
                provider.retrieve_filtered(request, filters)
                if isinstance(provider, FilteredLocalRetriever) else provider.retrieve(request)
            )
            candidates = list(islice(ranked, request.limit))
            completed.put((candidates, None))
        except RetrieverUnavailable:
            completed.put(([], "retriever_index_unavailable"))
        except Exception:
            completed.put(([], "retriever_failed"))
        finally:
            _WORKERS.release()

    try:
        Thread(target=run, daemon=True, name="documa-retriever").start()
    except RuntimeError:
        _WORKERS.release()
        return [], "retriever_failed"
    try:
        return completed.get(timeout=timeout)
    except Empty:
        return [], "retriever_timeout"
