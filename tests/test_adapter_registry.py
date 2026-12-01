"""External adapter trust, lazy imports, and deterministic registration."""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from documa.adapters import AdapterSpec, ParserAdapter
from documa.adapters import registry
from documa.core.errors import DocumaError
from documa.core.ir import DocumentIR


class FixtureAdapter(ParserAdapter):
    name = "fixture_adapter"

    def parse(self, source, options=None):
        return DocumentIR(id="fixture", source_name=str(source), parser=self.name)


def specification(identifier="fixture", **changes):
    return replace(
        AdapterSpec(
            id=identifier,
            api_version=1,
            capabilities=frozenset({"parse"}),
            suffixes=(".fixture",),
            media_types=("application/x-documa-fixture",),
            provider="fixture",
            priority=5,
            factory=FixtureAdapter,
        ),
        **changes,
    )


def installed(monkeypatch, entries, *, enabled=True):
    loads = []

    def declare(name, spec):
        def load():
            loads.append(name)
            return spec

        return SimpleNamespace(name=name, group="documa.source_adapters", load=load)

    package = SimpleNamespace(
        entry_points=[declare(name, spec) for name, spec in entries.items()]
    )

    def lookup(name):
        assert name == "fixture-package"
        return package

    monkeypatch.setattr(registry, "distribution", lookup)
    if enabled:
        monkeypatch.setenv(
            "DOCUMA_SOURCE_ADAPTERS",
            json.dumps(
                [
                    {"distribution": "Fixture_Package", "entry_point": name}
                    for name in entries
                ]
            ),
        )
    else:
        monkeypatch.delenv("DOCUMA_SOURCE_ADAPTERS", raising=False)
    return loads


def test_external_adapter_requires_local_exact_entry_point_allowlist(monkeypatch):
    loads = installed(
        monkeypatch,
        {"enabled": specification(), "never": specification("other")},
        enabled=False,
    )
    with pytest.raises(DocumaError) as unapproved:
        registry.adapter_for_source("sample.fixture", adapter_id="fixture")
    assert unapproved.value.detail.code == "ADAPTER_ID_NOT_ALLOWED"
    assert not loads
    monkeypatch.setenv(
        "DOCUMA_SOURCE_ADAPTERS",
        json.dumps([{"distribution": "fixture-package", "entry_point": "enabled"}]),
    )
    assert registry.adapter_for_source("regular.md").name == "markdown"
    assert not loads
    assert (
        registry.adapter_for_source("sample.fixture", adapter_id="fixture")
        .parse("sample.fixture")
        .id
        == "fixture"
    )
    assert loads == ["enabled"]
    with pytest.raises(DocumaError) as forced:
        registry.adapter_for_source("regular.md", adapter_id="fixture")
    assert forced.value.detail.code == "ADAPTER_OVERRIDE_FORBIDDEN"
    assert loads == ["enabled"]


def test_media_match_and_priority_are_deterministic(monkeypatch):
    low = specification("suffix", priority=1)
    high = specification("priority", priority=2)
    mime = specification(
        "mime",
        suffixes=(".other",),
        media_types=("application/vnd.fixture",),
        priority=0,
    )

    def adapter_name(spec):
        def factory():
            instance = FixtureAdapter()
            instance.name = spec.id
            return instance

        return replace(spec, factory=factory)

    installed(
        monkeypatch,
        {
            "one": adapter_name(low),
            "two": adapter_name(high),
            "three": adapter_name(mime),
        },
    )
    assert registry.adapter_for_source("source.fixture").name == "priority"
    assert (
        registry.adapter_for_source(
            "source.fixture", media_type="Application/Vnd.Fixture; charset=utf-8"
        ).name
        == "mime"
    )
    assert registry.adapter_for_source("source.other", adapter_id="mime").name == "mime"


@pytest.mark.parametrize(
    ("specifications", "code"),
    [
        ({"one": specification(), "two": specification()}, "ADAPTER_ID_DUPLICATE"),
        ({"one": specification("markdown")}, "ADAPTER_ID_DUPLICATE"),
        (
            {"one": specification("one"), "two": specification("two")},
            "ADAPTER_SELECTION_AMBIGUOUS",
        ),
        ({"one": specification(api_version=999)}, "ADAPTER_API_VERSION_UNSUPPORTED"),
        ({"one": specification(priority=True)}, "ADAPTER_SPEC_INVALID"),
        ({"one": specification(factory=lambda: object())}, "ADAPTER_FACTORY_FAILED"),
    ],
)
def test_invalid_registry_state_is_structured(monkeypatch, specifications, code):
    installed(monkeypatch, specifications)
    with pytest.raises(DocumaError) as error:
        registry.adapter_for_source("sample.fixture")
    assert error.value.detail.code == code


def test_imports_only_selected_adapter_and_keeps_legacy_export():
    source = str(Path(__file__).resolve().parents[1] / "src")
    script = """
import sys
sys.path.insert(0, sys.argv[1])
from documa.adapters import adapter_for_source
from documa.adapters.registry import MarkdownAdapter
assert isinstance(adapter_for_source('sample.txt'), MarkdownAdapter)
from documa.adapters import MarkdownAdapter as OldPublicName
assert OldPublicName is MarkdownAdapter
assert 'documa.adapters.rust_pdf_adapter' not in sys.modules
assert 'documa.adapters.pymupdf_adapter' not in sys.modules
assert 'documa.adapters.rust_office_adapter' not in sys.modules
assert 'documa.adapters.docx_adapter' not in sys.modules
assert 'documa.adapters.pptx_adapter' not in sys.modules
assert 'documa.adapters.ipynb_adapter' not in sys.modules
"""
    subprocess.run(
        [sys.executable, "-I", "-B", "-c", script, source],
        check=True,
        capture_output=True,
        text=True,
    )
