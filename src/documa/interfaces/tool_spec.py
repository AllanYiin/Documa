"""Tool contracts shared by Python dispatch and its public projections."""

from __future__ import annotations

import json
from argparse import ArgumentParser, Namespace, _SubParsersAction
from copy import deepcopy
from dataclasses import dataclass, field
from inspect import Signature, signature
from typing import Annotated, Any, Callable


@dataclass(frozen=True)
class CliArgument:
    name: str
    flags: tuple[str, ...] = ()
    help: str | None = None
    options: dict[str, Any] = field(default_factory=dict)
    parameter: str | None = None
    invert: bool = False
    bind: bool = True
    decode_json: bool = False

    @property
    def handler_parameter(self) -> str:
        return self.parameter or self.name


@dataclass(frozen=True)
class CliMapping:
    command: str
    help: str
    arguments: tuple[CliArgument, ...]
    before: str | None = None
    group: str | None = None
    order: int = 0
    success_statuses: tuple[str, ...] = ("ok",)
    custom_dispatch: bool = False
    register: bool = True


@dataclass(frozen=True)
class ToolSpec:
    name: str
    title: str
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    annotations: dict[str, Any]
    handler_name: str
    profiles: frozenset[str]
    cli_mapping: CliMapping | None = None
    mcp_description: str | None = None
    mcp_order: int | None = None
    mcp_parameters: tuple[str, ...] | None = None
    mcp_annotations: tuple[tuple[str, Any], ...] = ()
    typed_schema_fields: tuple[str, ...] = ()

    def handler(self) -> Callable[..., dict[str, Any]]:
        # Handlers import the descriptors for discovery. Bind only when invoked.
        from documa.interfaces import tools

        return getattr(tools, self.handler_name)

    def mcp_signature(self, handler: Callable[..., Any]) -> Signature:
        handler_signature = signature(handler, eval_str=True)
        parameters = handler_signature.parameters
        annotations = dict(self.mcp_annotations)
        if self.typed_schema_fields:
            from pydantic import WithJsonSchema

            for name in self.typed_schema_fields:
                # Use the same advertised schema without coercing nested input
                # before the shared validator can check its original JSON types.
                annotation = annotations.get(name, parameters[name].annotation)
                annotations[name] = Annotated[
                    annotation,
                    WithJsonSchema(deepcopy(self.input_schema["properties"][name])),
                ]
        return handler_signature.replace(
            parameters=[
                parameters[name].replace(annotation=annotations[name])
                if name in annotations
                else parameters[name]
                for name in self.mcp_parameters or parameters
            ],
            return_annotation=str,
        )

    def default(self, name: str) -> Any:
        return self.input_schema["properties"][name]["default"]

    def descriptor(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "inputSchema": deepcopy(self.input_schema),
            "outputSchema": deepcopy(self.output_schema),
            "annotations": deepcopy(self.annotations),
        }

    def add_cli_command(self, subparsers: _SubParsersAction) -> None:
        mapping = self.cli_mapping
        if mapping is None or not mapping.register:
            return
        parser = subparsers.add_parser(mapping.command, help=mapping.help)
        self.add_cli_arguments(parser)

    def add_cli_arguments(self, parser: ArgumentParser) -> None:
        mapping = self.cli_mapping
        if mapping is None:
            return
        properties = self.input_schema["properties"]
        required = self.input_schema.get("required", ())
        for argument in mapping.arguments:
            parameter = argument.handler_parameter
            property_schema = properties.get(parameter, {}) if argument.bind else {}
            options: dict[str, Any] = {"help": argument.help}
            if argument.flags:
                options.update(
                    dest=argument.name, required=argument.bind and parameter in required
                )
            if "default" in property_schema:
                options["default"] = property_schema["default"]
            if "enum" in property_schema:
                options["choices"] = list(property_schema["enum"])
            schema_type = property_schema.get("type")
            if schema_type in ("integer", ["integer", "null"]):
                options["type"] = int
            if schema_type in ("number", ["number", "null"]):
                options["type"] = float
            options.update(argument.options)
            parser.add_argument(*(argument.flags or (argument.name,)), **options)

    def cli_arguments(self, args: Namespace) -> dict[str, Any]:
        mapping = self.cli_mapping
        if mapping is None:
            return {}
        kwargs = {}
        for argument in mapping.arguments:
            if argument.bind:
                value = getattr(args, argument.name)
                if argument.decode_json and value is not None:
                    value = json.loads(value)
                kwargs[argument.handler_parameter] = (
                    not value if argument.invert else value
                )
        return kwargs
