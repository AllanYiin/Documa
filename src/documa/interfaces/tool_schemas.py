"""JSON schemas for tool-calling and MCP wrappers."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from documa.interfaces.tool_profiles import allowed_tool_names
from documa.interfaces.tool_catalog import TOOL_BY_NAME, TOOL_SPECS


def documa_tool_schemas(profile: str = "admin") -> list[dict[str, Any]]:
    """Return stable tool descriptors for the selected visibility profile."""
    allowed = allowed_tool_names(profile)
    return [spec.descriptor() for spec in TOOL_SPECS if spec.name in allowed]


def _with_no_extra_properties(
    schema: dict[str, Any], *, require_all: bool
) -> dict[str, Any]:
    schema = deepcopy(schema)
    if schema.get("type") == "object":
        schema.setdefault("additionalProperties", False)
        properties = schema.get("properties", {})
        if require_all:
            schema["required"] = list(properties)
        for value in properties.values():
            if isinstance(value, dict):
                _apply_no_extra_properties(value, require_all=require_all)
    return schema


def _apply_no_extra_properties(
    schema: dict[str, Any],
    *,
    require_all: bool,
    nullable_types: bool = False,
) -> None:
    kind = schema.get("type")
    if kind == "object" or (nullable_types and kind == ["object", "null"]):
        schema.setdefault("additionalProperties", False)
        properties = schema.get("properties", {})
        if require_all:
            schema["required"] = list(properties)
        for value in properties.values():
            if isinstance(value, dict):
                _apply_no_extra_properties(
                    value, require_all=require_all, nullable_types=nullable_types
                )
    if (
        kind == "array" or (nullable_types and kind == ["array", "null"])
    ) and isinstance(schema.get("items"), dict):
        _apply_no_extra_properties(
            schema["items"], require_all=require_all, nullable_types=nullable_types
        )
    if nullable_types:
        for option in schema.get("anyOf", ()):
            _apply_no_extra_properties(
                option, require_all=require_all, nullable_types=True
            )


def openai_tool_schemas(
    *, strict: bool = False, profile: str = "admin"
) -> list[dict[str, Any]]:
    """Return OpenAI function-tool descriptors derived from Documa schemas."""

    tools = []
    for descriptor in documa_tool_schemas(profile=profile):
        parameters = _with_no_extra_properties(
            descriptor["inputSchema"], require_all=strict
        )
        spec = TOOL_BY_NAME.get(descriptor["name"])
        if strict and spec is not None:
            for field in spec.typed_schema_fields:
                _apply_no_extra_properties(
                    parameters["properties"][field],
                    require_all=True,
                    nullable_types=True,
                )
        tools.append(
            {
                "type": "function",
                "function": {
                    "name": descriptor["name"],
                    "description": descriptor["description"],
                    "parameters": parameters,
                    "strict": strict,
                },
            }
        )
    return tools
