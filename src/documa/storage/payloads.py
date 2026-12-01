"""Atomic UTF-8 output shared by the document pipeline and local stores."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from documa.core.ir import repair_surrogate_text, to_plain_data


def write_payload(path: str | Path, payload: Any) -> None:
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    text = (
        repair_surrogate_text(payload)
        if isinstance(payload, str)
        else json.dumps(to_plain_data(payload), ensure_ascii=False, indent=2)
    )
    temp_path = output_path.with_name(f"{output_path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temp_path.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        temp_path.replace(output_path)
    except Exception:
        try:
            temp_path.unlink()
        except OSError:
            pass
        raise
