"""Local response accounting for compact tools."""

from __future__ import annotations

from hashlib import sha256
import json
from typing import Any

from documa.core.token_counting import TokenCounter


def compact_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def request_digest(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return sha256(encoded.encode("utf-8")).hexdigest()


def fit_response(
    payload: dict[str, Any], counter: TokenCounter, limit: int, *, truncated: bool
) -> dict[str, Any] | None:
    budget = {"encoding": counter.name.removeprefix("tiktoken:"), "limit": limit, "used": 0, "truncated": truncated}
    response = {**payload, "budget": budget}
    for _ in range(4):
        used = counter.count(compact_json(response))
        if used == budget["used"]:
            return response if used <= limit else None
        budget["used"] = used
    return None
