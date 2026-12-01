"""Deterministic CJK n-gram and boundary-entropy terms for text indexes."""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any


_EN_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9_+\-]{1,}")


_MIXED_TOKEN = re.compile(
    r"(?:[A-Za-z0-9]+[\u4e00-\u9fff]+|[\u4e00-\u9fff]+[A-Za-z0-9]+)[A-Za-z0-9\u4e00-\u9fff]*"
)


_SENTENCE_SPLIT = re.compile(r"[，。！？；：、,.!?;:\n\r\t ]+")


def _is_cjk(ch: str) -> bool:
    return "\u4e00" <= ch <= "\u9fff"


def _text_terms(text: str, *, min_len: int = 2, max_len: int = 8) -> Counter[str]:
    terms: Counter[str] = Counter()
    for match in _EN_TOKEN.finditer(text):
        terms[match.group(0).casefold()] += 1
    for match in _MIXED_TOKEN.finditer(text):
        terms[match.group(0)] += 1
    for sentence in _SENTENCE_SPLIT.split(text):
        chars = [ch for ch in sentence if _is_cjk(ch)]
        for start in range(len(chars)):
            for length in range(min_len, max_len + 1):
                end = start + length
                if end > len(chars):
                    break
                terms["".join(chars[start:end])] += 1
    return terms


def _neighbor_counters(
    text: str, *, min_len: int = 2, max_len: int = 8
) -> tuple[dict[str, Counter[str]], dict[str, Counter[str]]]:
    left: dict[str, Counter[str]] = {}
    right: dict[str, Counter[str]] = {}
    for sentence in _SENTENCE_SPLIT.split(text):
        chars = [ch for ch in sentence if _is_cjk(ch)]
        for start in range(len(chars)):
            for length in range(min_len, max_len + 1):
                end = start + length
                if end > len(chars):
                    break
                token = "".join(chars[start:end])
                left.setdefault(token, Counter())[
                    chars[start - 1] if start > 0 else "<BOS>"
                ] += 1
                right.setdefault(token, Counter())[
                    chars[end] if end < len(chars) else "<EOS>"
                ] += 1
    return left, right


def _entropy(counter: Counter[str]) -> float:
    total = sum(counter.values())
    if total <= 0:
        return 0.0
    return -sum((count / total) * math.log(count / total) for count in counter.values())


def _rank_new_words(
    term_freq: Counter[str],
    child_support: Counter[str],
    left_neighbors: dict[str, Counter[str]],
    right_neighbors: dict[str, Counter[str]],
    *,
    min_support: int,
    min_freq: int,
    top_k: int,
) -> list[dict[str, Any]]:
    ranked = []
    for term, freq in term_freq.items():
        if not all(_is_cjk(ch) for ch in term):
            continue
        support = child_support.get(term, 1)
        if freq < min_freq or support < min_support:
            continue
        left_entropy = _entropy(left_neighbors.get(term, Counter()))
        right_entropy = _entropy(right_neighbors.get(term, Counter()))
        freedom = min(left_entropy, right_entropy)
        if freedom <= 0 and support > 1:
            freedom = math.log(support + 1)
        score = freq * max(1, support) * max(freedom, 0.1) * min(len(term), 6)
        ranked.append(
            (
                score,
                {
                    "term": term,
                    "freq": freq,
                    "support": support,
                    "left_entropy": round(left_entropy, 4),
                    "right_entropy": round(right_entropy, 4),
                    "score": round(score, 4),
                },
            )
        )
    ranked.sort(key=lambda item: item[0], reverse=True)
    return [item for _, item in ranked[:top_k]]


def extract_new_word_terms(text: str, *, top_k: int = 12) -> list[dict[str, Any]]:
    """Return deterministic CJK new-word metadata for non-DocumentIR callers."""

    term_frequency = _text_terms(text)
    left_neighbors, right_neighbors = _neighbor_counters(text)
    support = Counter({term: 1 for term in term_frequency})
    return _rank_new_words(
        term_frequency,
        support,
        left_neighbors,
        right_neighbors,
        min_support=1,
        min_freq=2,
        top_k=max(0, top_k),
    )
