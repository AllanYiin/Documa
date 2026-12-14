"""Opt-in, local math OCR. No provider is loaded or invoked during parsing."""
from __future__ import annotations

import base64
import binascii
from collections.abc import Mapping
import hashlib
import math
import re
from threading import BoundedSemaphore, Event, Thread
from time import monotonic
from typing import Any

from . import OfficeError
from .types import MathCandidate, MathProvider

_SLOTS = BoundedSemaphore(4)
_MAX = 64 * 1024
_COMMANDS = frozenset("""
frac dfrac tfrac sqrt sum prod int iint iiint oint lim sin cos tan log ln exp min max pi
alpha beta gamma delta epsilon theta eta lambda mu nu sigma phi omega Gamma Delta Theta
Lambda Sigma Phi Omega infty partial nabla cdot times div pm mp le ge ne leq geq neq
approx equiv to rightarrow leftarrow in subset subseteq cup cap forall exists ldots cdots
hat bar overline underline vec dot ddot tilde left right lbrace rbrace langle rangle
mathrm mathbf mathit mathbb text operatorname
""".split())
_TEX = re.compile(r"\\(?:[a-zA-Z]+|[,;! %&#_{}|])")


def _validate(raw: Any, asset_id: str) -> MathCandidate:
    if not isinstance(raw, Mapping):
        raise OfficeError("OCR_INVALID", "The provider must return a mapping.")
    value = raw.get("latex")
    confidence = raw.get("confidence")
    if not isinstance(value, str) or not value.strip() or len(value) > _MAX:
        raise OfficeError("OCR_INVALID", "Expected a non-empty math fragment up to 64 KiB.")
    try:
        size = len(value.encode("utf-8"))
    except UnicodeEncodeError:
        raise OfficeError("OCR_INVALID", "Invalid Unicode in math fragment.") from None
    if size > _MAX:
        raise OfficeError("OCR_INVALID", "Math fragment exceeds 64 KiB.")
    if confidence is not None and (isinstance(confidence, bool)
                                   or not isinstance(confidence, (int, float))
                                   or not 0 <= confidence <= 1 or not math.isfinite(confidence)):
        raise OfficeError("OCR_INVALID", "Confidence must be null or in [0, 1].")
    i = depth = 0
    while i < len(value):
        ch = value[i]
        if ch == "\\":
            match = _TEX.match(value, i)
            if not match or (match[0][1].isalpha() and match[0][1:] not in _COMMANDS):
                raise OfficeError("OCR_INVALID", "Unapproved math command.")
            i = match.end()
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        elif not (ch.isalnum() or ch in " +-*/=.,:;()[]^_!?'|∑∏∫√∞×÷±≤≥≠→∂π"):
            raise OfficeError("OCR_INVALID", "Unsupported character in math fragment.")
        if depth < 0 or depth > 128 or value.startswith("^^", i):
            raise OfficeError("OCR_INVALID", "Invalid math fragment.")
        i += 1
    if depth:
        raise OfficeError("OCR_INVALID", "Unbalanced braces.")
    return {"asset_id": asset_id, "latex": value.strip(), "confidence": confidence,
            "review_required": True}


def recognize_math(asset: Mapping[str, Any], provider: MathProvider, *,
                   timeout_ms: int = 5000, cancel: Event | None = None) -> MathCandidate:
    """Run a caller-selected trusted local provider with cooperative cancellation.

    A timeout abandons late results. Providers must observe cancel and deadline,
    because Python cannot forcibly stop a running thread.
    """
    if not callable(provider):
        raise OfficeError("OCR_UNAVAILABLE", "Select a local math provider.", True)
    if not isinstance(asset, Mapping) or not asset.get("data_base64"):
        raise OfficeError("OCR_UNAVAILABLE", "Select an inline image.", True)
    if isinstance(timeout_ms, bool) or not isinstance(timeout_ms, int) or not 0 < timeout_ms <= 86_400_000:
        raise OfficeError("INVALID_OPTIONS", "timeout_ms must be between 1 and 86400000.")
    if cancel is not None and not isinstance(cancel, Event):
        raise OfficeError("INVALID_OPTIONS", "cancel must be a threading.Event.")
    name, mime, encoded = asset.get("id"), asset.get("mime_type"), asset["data_base64"]
    if not all(isinstance(x, str) and x for x in (name, mime, encoded)):
        raise OfficeError("OCR_INVALID", "Invalid inline asset.")
    try:
        data = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        raise OfficeError("OCR_INVALID", "Invalid image encoding.") from None
    digest = hashlib.sha256(data).hexdigest()
    signatures = {"image/png": (b"\x89PNG\r\n\x1a\n",), "image/jpeg": (b"\xff\xd8\xff",),
                  "image/gif": (b"GIF87a", b"GIF89a"), "image/bmp": (b"BM",),
                  "image/tiff": (b"II*\x00", b"MM\x00*")}
    if digest != asset.get("sha256") or not data.startswith(signatures.get(mime, ())):
        raise OfficeError("OCR_INVALID", "Check image type and digest.")
    if cancel is not None and cancel.is_set():
        raise OfficeError("OCR_CANCELLED", "Recognition was cancelled.", True)
    if not _SLOTS.acquire(blocking=False):
        raise OfficeError("OCR_UNAVAILABLE", "Local recognizers are busy.", True)
    deadline = monotonic() + timeout_ms / 1000
    stop, done = Event(), Event()
    result = []

    def worker():
        try:
            if not stop.is_set():
                value = provider(data, mime_type=mime, sha256=digest, deadline=deadline, cancel=stop)
                if not stop.is_set():
                    result.append(_validate(value, name))
        except Exception:
            # Provider exceptions may contain document contents or paths.
            pass
        finally:
            _SLOTS.release()
            done.set()

    try:
        Thread(target=worker, daemon=True, name="office-math-ocr").start()
    except RuntimeError:
        _SLOTS.release()
        raise OfficeError("OCR_UNAVAILABLE", "Cannot start local recognizer.", True) from None
    try:
        while True:
            if cancel is not None and cancel.is_set():
                raise OfficeError("OCR_CANCELLED", "Recognition was cancelled.", True)
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise OfficeError("OCR_TIMEOUT", "Local recognition timed out.", True)
            if done.is_set():
                if not result:
                    raise OfficeError("OCR_INVALID", "No valid math fragment was returned.")
                return result[0]
            done.wait(min(remaining, 0.02))
    finally:
        stop.set()
