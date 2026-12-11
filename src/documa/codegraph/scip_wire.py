"""Read the supported fields of the SCIP Protobuf protocol on demand."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from documa.codegraph.errors import CodeGraphError

MAX_SCIP_BYTES = 64 * 1024 * 1024


@lru_cache(maxsize=1)
def _index_type():
    """Field numbers follow https://github.com/scip-code/scip/blob/main/scip.proto."""
    try:
        from google.protobuf import descriptor_pb2, descriptor_pool, message_factory
    except ImportError as exc:
        raise CodeGraphError("SCIP_DECODER_UNAVAILABLE", "Install documa[code] to decode SCIP indexes.") from exc

    descriptor = descriptor_pb2.FileDescriptorProto(name="documa_scip_subset.proto", package="documa_scip", syntax="proto3")
    field_types = descriptor_pb2.FieldDescriptorProto
    wire = {"int": field_types.TYPE_INT32, "text": field_types.TYPE_STRING, "bool": field_types.TYPE_BOOL}
    messages = {
        "Index": [("metadata", 1, "Metadata"), ("documents", 2, "Document[]")],
        "Metadata": [("version", 1, "int"), ("tool_info", 2, "ToolInfo"), ("project_root", 3, "text"),
                     ("text_document_encoding", 4, "int")],
        "ToolInfo": [("name", 1, "text"), ("version", 2, "text")],
        "Document": [("relative_path", 1, "text"), ("occurrences", 2, "Occurrence[]"),
                     ("symbols", 3, "SymbolInformation[]"), ("language", 4, "text"),
                     ("text", 5, "text"), ("position_encoding", 6, "int")],
        "SymbolInformation": [("symbol", 1, "text"), ("documentation", 3, "text[]"), ("relationships", 4, "Relationship[]"),
                              ("kind", 5, "int"), ("display_name", 6, "text")],
        "Relationship": [("symbol", 1, "text"), ("is_reference", 2, "bool"), ("is_definition", 5, "bool")],
        "Occurrence": [("range", 1, "int[]"), ("symbol", 2, "text"), ("symbol_roles", 3, "int"),
                       ("single_line_range", 8, "SingleLineRange"), ("multi_line_range", 9, "MultiLineRange")],
        "SingleLineRange": [("line", 1, "int"), ("start_character", 2, "int"), ("end_character", 3, "int")],
        "MultiLineRange": [("start_line", 1, "int"), ("start_character", 2, "int"),
                          ("end_line", 3, "int"), ("end_character", 4, "int")],
    }
    for name, fields in messages.items():
        message = descriptor.message_type.add(name=name)
        for field_name, number, kind in fields:
            repeated = kind.endswith("[]")
            kind = kind[:-2] if repeated else kind
            field = message.field.add(name=field_name, number=number)
            field.label = field_types.LABEL_REPEATED if repeated else field_types.LABEL_OPTIONAL
            field.type = wire.get(kind, field_types.TYPE_MESSAGE)
            if kind not in wire:
                field.type_name = f".documa_scip.{kind}"
    pool = descriptor_pool.DescriptorPool()
    pool.Add(descriptor)
    return message_factory.GetMessageClass(pool.FindMessageTypeByName("documa_scip.Index"))


def load_scip_index(path: Path):
    """Load a bounded local index and return the decoded message and original bytes."""
    index = _index_type()()
    from google.protobuf.message import DecodeError

    try:
        with path.open("rb") as stream:
            raw = stream.read(MAX_SCIP_BYTES + 1)
    except OSError as exc:
        raise CodeGraphError("SCIP_INDEX_UNREADABLE", "The local SCIP index could not be read.") from exc
    if not raw or len(raw) > MAX_SCIP_BYTES:
        raise CodeGraphError("SCIP_INDEX_SIZE_INVALID", "Provide a SCIP index between 1 byte and 64 MiB.")
    try:
        index.ParseFromString(raw)
    except DecodeError as exc:
        raise CodeGraphError("SCIP_INDEX_INVALID", "The input is not a valid SCIP Protobuf index.") from exc
    if not index.HasField("metadata") or not index.documents:
        raise CodeGraphError("SCIP_INDEX_INVALID", "The SCIP index must contain metadata and documents.")
    return index, raw
