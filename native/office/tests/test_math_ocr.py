from __future__ import annotations

import base64
import hashlib
from pathlib import Path
from threading import Event
import time
import pytest
import rust_office


@pytest.fixture
def image():
    doc = Path(__file__).resolve().parents[1] / "fixtures/docx-image-link.docx"
    return next(e["asset"] for e in rust_office.open(doc) if e["event"]=="asset")


def test_local_opt_in(image):
    calls = []
    def provider(data, *, mime_type, sha256, deadline, cancel):
        calls.append((data, mime_type, sha256))
        assert deadline > time.monotonic() and not cancel.is_set()
        return {"latex": r"\frac{x}{y}", "confidence": 0.98, "review_required": False}
    assert not calls
    before = dict(image)
    result = rust_office.recognize_math(image, provider)
    assert image == before
    assert calls == [(base64.b64decode(image["data_base64"]),image["mime_type"],image["sha256"])]
    assert result == {"asset_id":image["id"],"latex":r"\frac{x}{y}","confidence":0.98,"review_required":True}


def test_unavailable_or_invalid_assets(image):
    invoked = []
    def provider(*args, **kwargs):
        invoked.append(True)
    for asset in [None, {}, dict(image,data_base64="",metadata={"data_omitted": True})]:
        with pytest.raises(rust_office.OfficeError,match="OCR_UNAVAILABLE"):
            rust_office.recognize_math(asset, provider)
    with pytest.raises(rust_office.OfficeError,match="OCR_UNAVAILABLE"):
        rust_office.recognize_math(image,None)
    for asset in [dict(image,sha256="0"*64),dict(image,mime_type="text/plain"),dict(image,data_base64="!"),
                  dict(image,data_base64="YQ==",sha256=hashlib.sha256(b"a").hexdigest())]:
        with pytest.raises(rust_office.OfficeError,match="OCR_INVALID"):
            rust_office.recognize_math(asset,provider)
    assert not invoked


@pytest.mark.parametrize("value", [
    None, "x", {}, {"latex":""}, {"latex":r"\input{doc}"}, {"latex":r"\href{a}{b}"},
    {"latex":"^^41"}, {"latex":"{x"}, {"latex":"$x$"}, {"latex":"<img>"},
    {"latex":"x"*65537},{"latex":"數"*23000},{"latex":"x","confidence":float("nan")},
    {"latex":"x","confidence":1.1}, {"latex":"x","confidence":True},
])
def test_invalid_response(image,value):
    with pytest.raises(rust_office.OfficeError,match="OCR_INVALID"):
        rust_office.recognize_math(image, lambda *a,**k:value)


@pytest.mark.parametrize("kind",["timeout","cancel"])
def test_late_result_ignored(image,kind):
    cancelled,finished=Event(),Event()
    def provider(*args,**opts):
        if kind=="cancel":
            cancelled.set()
        if opts["cancel"].wait(2):
            finished.set()
        return {"latex":"late"}
    with pytest.raises(rust_office.OfficeError,match="OCR_TIMEOUT" if kind=="timeout" else "OCR_CANCELLED"):
        rust_office.recognize_math(image,provider,timeout_ms=200 if kind=="timeout" else 3000,cancel=cancelled)
    assert finished.wait(2)
    assert "latex" not in image
    assert rust_office.recognize_math(image,lambda *a,**k:{"latex":"ok"})["latex"] == "ok"
