from __future__ import annotations

from threading import Event

import pytest

from documa.interfaces import topic_synthesis


class Counter:
    name = "test:unicode"

    def count(self, value):
        return len(value)


class Host:
    supports_streaming = True
    enforces_token_limits = True

    def __init__(self, count=320, usage=None):
        self.count = count
        self.usage = usage if usage is not None else topic_synthesis.SynthesisUsage(320, 18, 20)
        self.calls = []
        self.steps = []
        self.closed = False

    def count_input_tokens(self, messages):
        self.messages = messages
        return self.count

    def stream(self, messages, *, max_input_tokens, max_output_tokens, cancelled):
        self.calls.append((max_input_tokens, max_output_tokens))
        try:
            self.steps.append("first")
            yield "Finding "
            self.steps.append("second")
            yield "[s1]."
            if self.usage is not False:
                yield self.usage
        finally:
            self.closed = True


def _page(facets, *, absent=(), continuation=None):
    items, evidence, quotes = [], [], []
    for question in facets:
        identifier = question["question_id"]
        refs = [] if identifier in absent else [identifier]
        items.append({"question_id": identifier, "refs": refs, "status": "hits" if refs else "limited"})
        if refs:
            evidence.append({
                "id": identifier, "quote_id": identifier, "state": "verified", "source_hash": "sha256:test",
                "document_id": "document-" + identifier, "block_id": "section-1",
            })
            quotes.append({"id": identifier, "text": "Verified evidence about " + identifier})
    return {
        "status": "partial" if continuation else "ok", "items": items, "evidence": evidence, "quotes": quotes,
        **({"continuation": {"cursor": continuation, "question_ids": list(absent)}} if continuation else {}),
    }


@pytest.fixture
def local(monkeypatch):
    calls = []

    def search(facets, **kwargs):
        calls.append((facets, kwargs))
        return _page(facets)

    monkeypatch.setattr(topic_synthesis, "get_local_token_counter", Counter)
    monkeypatch.setattr(topic_synthesis, "search_collection_batch_tool", search)
    return calls


QUESTIONS = [{"question_id": "q1", "query": "low temperature"}, {"question_id": "q2", "query": "high temperature"}]


def test_topic_synthesis_requires_explicit_host_capability(local):
    host = Host()
    assert list(topic_synthesis.synthesize_collection(QUESTIONS, host=host))[-1]["reason"] == "SYNTHESIS_NOT_REQUESTED"
    assert not local
    host.enforces_token_limits = False
    evidence, result = list(topic_synthesis.synthesize_collection(QUESTIONS, requested=True, host=host))
    assert evidence["items"] and result["reason"] == "HOST_CAPABILITY_UNAVAILABLE"
    assert not host.calls


def test_topic_synthesis_streams_with_hard_limits_and_reports_host_usage(local):
    host = Host()
    phases = [*QUESTIONS, {"question_id": "q3", "query": "moisture"}, {"question_id": "q4", "query": "pressure"}]
    events = list(topic_synthesis.synthesize_collection(phases, requested=True, host=host, document_ids=["accepted"]))
    assert [len(facets) for facets, _ in local] == [3, 1]
    assert all(kwargs["route"] == "topics" and kwargs["document_ids"] == ["accepted"] for _, kwargs in local)
    assert all("Verified evidence" in item["text"] for item in events[0]["items"])
    assert events[0]["rounds"] == 2 and not events[0]["uncovered_facets"]
    assert [item["text"] for item in events if item["type"] == "delta"] == ["Finding ", "[s1]."]
    assert events[-1]["usage"] == {"input_tokens": 320, "output_tokens": 18, "cached_input_tokens": 20}
    assert events[-1]["status"] == "complete" and host.closed
    assert host.calls == [(8000, 1000)]


def test_topic_synthesis_cancels_native_stream_without_fetching_another_delta(local):
    host = Host()
    cancel = Event()
    events = topic_synthesis.synthesize_collection(QUESTIONS, requested=True, host=host, cancelled=cancel.is_set)
    assert next(events)["type"] == "evidence"
    assert next(events)["text"] == "Finding "
    cancel.set()
    assert list(events) == [{"type": "result", "status": "partial", "reason": "CANCELLED"}]
    assert host.closed and host.steps == ["first"] and len(local) == 1


def test_topic_synthesis_declines_an_oversized_prompt_before_contacting_model(local):
    host = Host(count=8001)
    result = list(topic_synthesis.synthesize_collection(QUESTIONS, requested=True, host=host))[-1]
    assert result["reason"] == "INPUT_BUDGET_UNAVAILABLE_OR_EXCEEDED"
    assert not host.calls


def test_topic_synthesis_needs_real_usage_to_complete(local):
    host = Host(usage=False)
    result = list(topic_synthesis.synthesize_collection(QUESTIONS, requested=True, host=host))[-1]
    assert result["reason"] == "HOST_USAGE_UNAVAILABLE" and host.closed
    high = Host(usage=topic_synthesis.SynthesisUsage(320, 1001))
    result = list(topic_synthesis.synthesize_collection(QUESTIONS, requested=True, host=high))[-1]
    assert result["reason"] == "HOST_BUDGET_RECEIPT_INVALID" and high.closed


def test_topic_synthesis_continues_only_for_an_uncovered_facet(monkeypatch, local):
    def search(facets, **kwargs):
        local.append((facets, kwargs))
        if kwargs["cursor"] is None:
            return _page(facets, absent=["q2"], continuation="same-snapshot")
        return _page(facets)

    monkeypatch.setattr(topic_synthesis, "search_collection_batch_tool", search)
    evidence, result = list(topic_synthesis.synthesize_collection(QUESTIONS, requested=True))
    assert not evidence["uncovered_facets"] and evidence["rounds"] == 2
    assert len(evidence["items"]) == 2
    assert local[1][1]["cursor"] == "same-snapshot"
    assert result["reason"] == "HOST_CAPABILITY_UNAVAILABLE"
