"""Workspace identity and registered SQLite index paths."""

from __future__ import annotations

import os
import re
from pathlib import Path

from documa.codegraph.errors import CodeGraphError
from documa.codegraph.models import stable_id

SYNC_LOCK_TIMEOUT_SECONDS = 30.0


def workspace_id_for_root(root: str | Path) -> str:
    normalized = (
        Path(root).resolve().as_posix().casefold()
        if os.name == "nt"
        else Path(root).resolve().as_posix()
    )
    return stable_id("cw", normalized)


def codegraph_root(store_dir: str | Path = ".documa") -> Path:
    return Path(store_dir) / "code"


def index_path(workspace_id: str, store_dir: str | Path = ".documa") -> Path:
    if not re.fullmatch(r"cw_[0-9a-f]{24}", workspace_id):
        raise CodeGraphError(
            "CODE_GRAPH_NOT_FOUND", "Code graph workspace ID is invalid."
        )
    return codegraph_root(store_dir) / workspace_id / "graph.sqlite"
