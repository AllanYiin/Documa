"""Carry curated number rules into a newly trained dictionary."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def read_dictionary_number_settings(path: Path | None) -> dict[str, Any] | None:
    if path is None:
        return None
    source = json.loads(path.read_text(encoding="utf-8-sig"))
    if (
        not isinstance(source, dict)
        or source.get("schemaVersion") != 2
        or not isinstance(source.get("entries"), dict)
        or not isinstance(source.get("numberSettings"), dict)
    ):
        raise ValueError(f"{path} 須為包含 numberSettings 的 v2 主詞典")
    return source["numberSettings"]
