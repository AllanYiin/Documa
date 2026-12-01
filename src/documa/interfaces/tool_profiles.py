"""Documa-owned MCP/tool visibility profiles.

Profiles are a server policy, not an MCP client capability.  Every call path
must still enforce the same allow-list used for discovery.
"""

from __future__ import annotations

from documa.interfaces.tool_catalog import TOOL_SPECS


# The agent profile must cover the full evidence workflow in the documa-evidence
# skill: overview (block_tree/list_blocks), search, read, neighbor escalation
# (source_window/block_xref), and citation close-out.
TOOL_PROFILES = {
    profile: {spec.name for spec in TOOL_SPECS if profile in spec.profiles}
    for profile in ("agent", "advanced", "admin")
}
AGENT_TOOLS = TOOL_PROFILES["agent"]
ADVANCED_TOOLS = TOOL_PROFILES["advanced"]
ADMIN_TOOLS = TOOL_PROFILES["admin"]


def allowed_tool_names(profile: str = "admin") -> set[str]:
    normalized = profile.casefold()
    if normalized not in TOOL_PROFILES:
        raise ValueError(f"Unknown Documa tool profile: {profile}")
    return set(TOOL_PROFILES[normalized])
