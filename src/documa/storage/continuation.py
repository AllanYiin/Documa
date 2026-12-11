"""Storage-bound continuation signing with an atomically created local key."""

from __future__ import annotations

import base64
import binascii
import hmac
import json
from pathlib import Path
import secrets
from typing import Any

from filelock import FileLock

from documa.core.response_budget import compact_json


def _cursor_key(store: Path, *, create: bool) -> bytes:
    path = store / ".continuation-key"
    try:
        key = path.read_bytes()
    except FileNotFoundError:
        if not create:
            raise ValueError("The continuation key is unavailable.") from None
        with FileLock(str(path) + ".lock", timeout=5):
            if not path.exists():
                # Readers see either the old state or all of the new key.
                temporary = path.with_suffix(".pending-key")
                temporary.write_bytes(secrets.token_bytes(32))
                temporary.replace(path)
            key = path.read_bytes()
    if len(key) != 32:
        raise ValueError("The continuation key is invalid.")
    return key


def seal_cursor(store: Path, state: dict[str, Any], *, key: bytes | None = None) -> str:
    if key is None:
        key = _cursor_key(store, create=True)
    data = compact_json(state).encode("utf-8")
    signature = hmac.digest(key, data, "sha256")
    return base64.urlsafe_b64encode(signature + data).decode("ascii").rstrip("=")


def open_cursor(store: Path, cursor: str, *, key: bytes | None = None) -> dict[str, Any]:
    if not isinstance(cursor, str) or not 1 <= len(cursor) <= 2048:
        raise ValueError("The continuation is invalid.")
    try:
        decoded = base64.b64decode(cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True)
        # Reject encodings with alternate padding bits.
        if base64.urlsafe_b64encode(decoded).decode("ascii").rstrip("=") != cursor:
            raise ValueError("The continuation is invalid.")
        signature, data = decoded[:32], decoded[32:]
        expected = hmac.digest(key if key is not None else _cursor_key(store, create=False), data, "sha256")
        if not hmac.compare_digest(signature, expected):
            raise ValueError("The continuation is invalid.")
        state = json.loads(data)
        if not isinstance(state, dict):
            raise ValueError("The continuation is invalid.")
        return state
    except (binascii.Error, UnicodeError, OSError, ValueError):
        raise ValueError("The continuation is invalid.") from None
