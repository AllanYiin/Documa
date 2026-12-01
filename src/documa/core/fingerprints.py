"""Stable fingerprints for lexical retrieval."""

from __future__ import annotations

import hashlib
import re


def stable_simhash(text: str, bits: int = 64) -> int:
    """Stable SimHash; Python's process-randomized hash() is never used."""
    tokens = re.findall(r"[a-z0-9_+\-]{2,}|[\u4e00-\u9fff]{2,}", text.casefold())
    weights = [0] * bits
    for token in tokens:
        digest = int.from_bytes(hashlib.blake2b(token.encode("utf-8"), digest_size=bits // 8).digest(), "big")
        for index in range(bits):
            weights[index] += 1 if digest & (1 << index) else -1
    return sum((1 << index) for index, value in enumerate(weights) if value >= 0)
