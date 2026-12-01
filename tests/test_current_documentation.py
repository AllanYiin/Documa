"""Keep current documentation tied to the real CLI, profiles, and release tags."""

from pathlib import Path
import runpy

import pytest


ROOT = Path(__file__).resolve().parents[1]
DOCS = runpy.run_path(str(ROOT / "scripts/verify_current_documentation.py"))


def test_current_architecture_matches_public_contract():
    DOCS["verify"](ROOT)


def test_stale_tool_or_wheel_is_rejected():
    current = (ROOT / DOCS["CURRENT"]).read_text(encoding="utf-8")
    inventory = DOCS["inventory"](ROOT)
    changed_tool = current.replace("documa_read_blocks", "documa_read_blocks_old", 1)
    changed_wheel = current.replace("cp310-cp310-win_amd64", "cp311-cp311-win_amd64", 1)
    for changed in changed_tool, changed_wheel:
        with pytest.raises(ValueError, match="runtime inventory differs"):
            DOCS["validate_inventory"](changed, inventory)


def test_broken_repository_link_is_rejected(tmp_path):
    relative = tmp_path / "manual.md"
    with pytest.raises(ValueError, match="broken local link"):
        DOCS["validate_links"]("[Metadata](missing.md)", relative, tmp_path)
