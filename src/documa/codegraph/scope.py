"""Source boundaries, scope normalization, and manifest discovery."""

from __future__ import annotations

import fnmatch
import os
import subprocess
from pathlib import Path
from typing import Any, Iterable


from documa.codegraph.document_adapter import (
    RepositoryDocumentAdapter,
    is_repository_markdown,
)
from documa.codegraph.models import (
    sha256_bytes,
)
from documa.codegraph.python_adapter import PythonCodeAdapter
from documa.codegraph.rust_adapter import RustCodeAdapter


from documa.codegraph.errors import CodeGraphError

DEFAULT_EXCLUDED_DIRS = {
    ".git",
    ".documa",
    ".hg",
    ".svn",
    ".tox",
    ".venv",
    "venv",
    "env",
    "node_modules",
    "build",
    "dist",
    "target",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
}


def _inside(root: Path, path: Path) -> bool:
    return path == root or root in path.parents


def _normalize_source_roots(
    root: Path, source_roots: Iterable[str | Path] | None
) -> list[Path]:
    if source_roots is None:
        candidate = root / "src"
        roots = [candidate] if candidate.is_dir() else [root]
    else:
        roots = [
            (root / value).resolve()
            if not Path(value).is_absolute()
            else Path(value).resolve()
            for value in source_roots
        ]
    if root not in roots:
        roots.append(root)
    for item in roots:
        if not item.is_dir() or not _inside(root, item):
            raise CodeGraphError(
                "CODE_SOURCE_ROOT_INVALID",
                f"Source root is missing or escapes the workspace: {item}",
            )
    return sorted(set(roots), key=lambda value: (-len(value.parts), value.as_posix()))


def _is_selected(
    relative: str,
    include: list[str] | None,
    exclude: list[str] | None,
    document_paths: set[str],
    languages: set[str],
) -> bool:
    parts = PurePathParts(relative)
    if any(part in DEFAULT_EXCLUDED_DIRS for part in parts):
        return False
    if include and not any(fnmatch.fnmatch(relative, pattern) for pattern in include):
        return False
    if exclude and any(fnmatch.fnmatch(relative, pattern) for pattern in exclude):
        return False
    return (
        ("python" in languages and relative.endswith(".py"))
        or (
            "rust" in languages
            and (relative.endswith(".rs") or parts[-1] == "Cargo.toml")
        )
        or is_repository_markdown(relative)
        or relative in document_paths
    )


def PurePathParts(relative: str) -> tuple[str, ...]:
    return tuple(part for part in relative.replace("\\", "/").split("/") if part)


def _git_listing(root: Path) -> bytes | None:
    # Ordinary Git roots need just one process. Probe subdirectories and
    # non-repositories before listing so a failed listing never widens scope.
    try:
        if not (root / ".git").exists():
            probe = subprocess.run(
                ["git", "-C", str(root), "rev-parse", "--is-inside-work-tree"],
                capture_output=True, check=False, timeout=10,
            )
            if probe.returncode or probe.stdout.strip() != b"true":
                return None
        return subprocess.run(
            ["git", "-C", str(root), "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
            capture_output=True, check=True, timeout=60,
        ).stdout
    except FileNotFoundError:
        return None
    except (OSError, subprocess.SubprocessError) as exc:
        raise CodeGraphError(
            "CODE_GRAPH_DISCOVERY_FAILED",
            "Could not inspect the selected repository with Git.",
        ) from exc


def _discover(root: Path, scope: dict[str, Any]) -> list[Path]:
    include, exclude = scope["include"], scope["exclude"]
    document_paths = set(scope["document_paths"])
    languages = set(scope["languages"])
    paths: set[Path] = set()
    for relative in document_paths:
        document = root / relative
        if document.resolve() != document:
            raise CodeGraphError(
                "CODE_DOCUMENT_OUTSIDE_SCOPE", f"Document location changed: {relative}"
            )
        if document.is_file() and _is_selected(
            relative, include, exclude, document_paths, languages
        ):
            paths.add(document)
    listed = _git_listing(root)
    if listed is not None:
        ordinary_dirs: dict[Path, bool] = {}
        for raw in listed.split(b"\0"):
            if not raw:
                continue
            relative = raw.decode("utf-8", errors="surrogateescape").replace("\\", "/")
            path = root / relative
            if not _is_selected(relative, include, exclude, document_paths, languages):
                # A symlink with a different extension may resolve to a source.
                # Never use the directory cache for approving a path for reading.
                parent = path.parent
                if parent not in ordinary_dirs:
                    ordinary_dirs[parent] = str(parent.resolve()) == str(parent)
                if ordinary_dirs[parent] and not path.is_symlink():
                    continue
            candidate = path.resolve()
            if _inside(root, candidate) and candidate.is_file() and _is_selected(
                candidate.relative_to(root).as_posix(), include, exclude, document_paths, languages
            ):
                paths.add(candidate)
        return sorted(paths, key=lambda value: value.as_posix())
    for directory, names, files in os.walk(root):
        names[:] = [name for name in names if name not in DEFAULT_EXCLUDED_DIRS]
        base = Path(directory)
        for name in files:
            candidate = (base / name).resolve()
            if not _inside(root, candidate):
                continue
            relative = candidate.relative_to(root).as_posix()
            if _is_selected(relative, include, exclude, document_paths, languages):
                paths.add(candidate)
    return sorted(paths, key=lambda value: value.as_posix())


def _source_root_for(path: Path, source_roots: list[Path]) -> Path:
    for root in source_roots:
        if path == root or root in path.parents:
            return root
    raise CodeGraphError(
        "CODE_SOURCE_OUTSIDE_ROOTS",
        f"Python source is outside configured roots: {path}",
    )


def _source_manifest(root: Path, scope: dict[str, Any]) -> dict[str, str]:
    try:
        return {
            candidate.relative_to(root).as_posix(): sha256_bytes(candidate.read_bytes())
            for candidate in _discover(root, scope)
        }
    except OSError as exc:
        raise CodeGraphError(
            "CODE_GRAPH_SOURCE_UNAVAILABLE",
            "Could not read the selected source manifest.",
        ) from exc


def _index_scope(
    root: Path,
    source_roots: list[Path],
    include: list[str] | None,
    exclude: list[str] | None,
    analysis_profile: str,
    document_paths: Iterable[str] | None,
    languages: Iterable[str] | None,
) -> dict[str, Any]:
    documents: set[str] = set()
    for path in document_paths or ():
        candidate = (root / path).resolve()
        if root not in candidate.parents or candidate.is_dir():
            raise CodeGraphError(
                "CODE_DOCUMENT_OUTSIDE_SCOPE",
                f"Document must be a file within the repository: {path}",
            )
        documents.add(candidate.relative_to(root).as_posix())
    selected = set(languages if languages is not None else ["python"])
    if not selected or selected - {"python", "rust"}:
        raise CodeGraphError(
            "CODE_LANGUAGE_INVALID",
            "Choose one or more supported code languages: python, rust.",
        )
    adapters = {RepositoryDocumentAdapter.name: RepositoryDocumentAdapter.version}
    if "python" in selected:
        adapters[PythonCodeAdapter.name] = PythonCodeAdapter.version
    if "rust" in selected:
        adapters[RustCodeAdapter.name] = RustCodeAdapter.capability_version()
    return {
        "source_roots": [value.relative_to(root).as_posix() for value in source_roots],
        "include": sorted(set(include or [])),
        "exclude": sorted(set(exclude or [])),
        "analysis_profile": analysis_profile,
        "document_paths": sorted(documents),
        "languages": sorted(selected),
        "adapters": adapters,
    }
