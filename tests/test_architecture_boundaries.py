"""Enforce the Documa dependency direction, including deferred imports."""

from __future__ import annotations

import ast
import sys
from importlib import import_module
from importlib.util import resolve_name
from pathlib import Path


DOMAIN_PACKAGES = {
    "core": {"core"},
    "documents": {"adapters", "collections", "exporters", "pipeline", "quality", "sources", "summarization", "viewer"},
    "skills": {"skills"},
    "codegraph": {"codegraph"},
    "context": {"context"},
    "shared": {"search", "storage", "_vendor"},
    "interface": {"interfaces", "cli", "install", "demo"},
}
ALLOWED_DOMAINS = {
    "core": {"core"},
    "facade": {"core", "shared", "documents"},
    "shared": {"core", "shared"},
    "documents": {"core", "shared", "documents"},
    "skills": {"core", "shared", "skills"},
    "codegraph": {"core", "shared", "codegraph"},
    "context": {"core", "shared", "documents", "skills", "codegraph", "context"},
    "interface": set(DOMAIN_PACKAGES),
}

# These are existing edges, with each removal assigned to the phase that owns the boundary.
LEGACY_IMPORTS = {
    ("documa.codegraph.document_adapter", "documa.adapters.registry"): (
        "Code Graph", "Registered parser for linked document input", "Stage 5",
    ),
}

CORE_LIBRARY_CONTRACTS = {
    "documa.core.schema_validation": {"jsonschema"},
    "documa.core.token_counting": {"anthropic", "tiktoken"},
}


def is_documa(module: str) -> bool:
    return module == "documa" or module.startswith("documa.")


def domain(module: str) -> str:
    if module in {"documa", "documa.search"}:
        return "facade"
    if module == "documa.search.sidecar":
        return "documents"
    component = module.split(".")[1]
    return next(name for name, packages in DOMAIN_PACKAGES.items() if component in packages)


def import_edges(modules: dict[str, tuple[str, str]]) -> dict[tuple[str, str], list[int]]:
    edges: dict[tuple[str, str], list[int]] = {}
    for module, (package, source) in modules.items():
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                targets = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                name = node.module or ""
                base = resolve_name("." * node.level + name, package) if node.level else name
                # From a package, select its submodule when present; a symbol belongs to the package.
                targets = [f"{base}.{alias.name}" if f"{base}.{alias.name}" in modules else base for alias in node.names]
            else:
                continue
            for target in set(targets):
                if target and module != target and (target in modules or not is_documa(target)):
                    edges.setdefault((module, target), []).append(node.lineno)
    return edges


def new_boundary_edges(edges: dict[tuple[str, str], list[int]]) -> set[tuple[str, str]]:
    violations = set()
    for source, target in edges:
        if is_documa(target):
            if (source, target) not in LEGACY_IMPORTS and domain(target) not in ALLOWED_DOMAINS[domain(source)]:
                violations.add((source, target))
        elif domain(source) == "core":
            package = target.split(".", 1)[0]
            if package not in sys.stdlib_module_names and package not in CORE_LIBRARY_CONTRACTS.get(source, ()):
                violations.add((source, target))
    return violations


def cross_domain_cyclic_edges(edges: dict[tuple[str, str], list[int]]) -> set[tuple[str, str]]:
    outgoing: dict[str, set[str]] = {}
    for source, target in edges:
        if is_documa(target):
            outgoing.setdefault(source, set()).add(target)

    def reaches(start: str, goal: str) -> bool:
        pending, seen = [start], set()
        while pending:
            node = pending.pop()
            if node == goal:
                return True
            if node not in seen:
                seen.add(node)
                pending.extend(outgoing.get(node, frozenset()) - seen)
        return False

    return {(source, target) for source, targets in outgoing.items() for target in targets
            if domain(source) != domain(target) and reaches(target, source)}


def test_documa_import_boundaries_and_cycles() -> None:
    src = Path(__file__).resolve().parents[1] / "src"
    modules = {}
    for path in (src / "documa").rglob("*.py"):
        parts = path.relative_to(src).with_suffix("").parts
        package = ".".join(parts[:-1])
        name = package if parts[-1] == "__init__" else ".".join(parts)
        modules[name] = (package, path.read_text(encoding="utf-8"))

    edges = import_edges(modules)
    cyclic = cross_domain_cyclic_edges(edges)
    violations = new_boundary_edges(edges) | cyclic
    assert not violations, [(source, target, edges[source, target]) for source, target in sorted(violations)]
    unused = set(LEGACY_IMPORTS) - edges.keys()
    assert not unused, f"Remove obsolete dependency exceptions: {sorted(unused)}"


def test_type_only_relative_import_can_violate_dependency_direction() -> None:
    modules = {
        "documa.core.fixture": ("documa.core", "if TYPE_CHECKING:\n    from ..interfaces import fixture\n"),
        "documa.interfaces.fixture": ("documa.interfaces", ""),
    }
    assert new_boundary_edges(import_edges(modules)) == {("documa.core.fixture", "documa.interfaces.fixture")}


def test_deferred_import_cannot_create_a_cross_domain_cycle() -> None:
    modules = {
        "documa.skills.fixture": ("documa.skills", "def load():\n    from documa.context.fixture import value\n"),
        "documa.context.fixture": ("documa.context", "from ..skills.fixture import load\n"),
    }
    assert cross_domain_cyclic_edges(import_edges(modules)) == {
        ("documa.skills.fixture", "documa.context.fixture"),
        ("documa.context.fixture", "documa.skills.fixture"),
    }


def test_core_cannot_import_an_external_parser() -> None:
    imports = import_edges({"documa.core.fixture": ("documa.core", "import pathlib\nimport pymupdf\n")})
    assert new_boundary_edges(imports) == {("documa.core.fixture", "pymupdf")}


def test_legacy_retrieval_imports_share_the_core_implementation() -> None:
    assert import_module("documa.interfaces.token_counting") is import_module("documa.core.token_counting")
    legacy = import_module("documa.interfaces.retrieval_policy")
    core = import_module("documa.core.fingerprints")
    assert legacy.stable_simhash is core.stable_simhash



def test_legacy_search_and_keyword_imports_preserve_public_functions() -> None:
    search = import_module("documa.search")
    sidecar = import_module("documa.search.sidecar")
    assert search.build_search_sidecar is sidecar.build_search_sidecar
    pipeline = import_module("documa.pipeline.block_keywords")
    core = import_module("documa.core.new_words")
    assert pipeline.extract_new_word_terms is core.extract_new_word_terms
