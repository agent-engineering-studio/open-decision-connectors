"""Toolkit per gli strumenti di fonte del server MCP ``od-connectors``."""

from od_connectors_toolkit.net import UnsafeAddress, is_internal_host, safe_client
from od_connectors_toolkit.params import ParamReason, CodComune, CodiceIstat, Lat, Limit, Lon, PublicUrl, Testo
from od_connectors_toolkit.results import source_fields
from od_connectors_toolkit.tool import (
    MAX_OPERATIONS,
    TEMI,
    Operation,
    SourceUnavailable,
    ToolRegistry,
    add_source_tool,
    assert_flat_schema,
    tool_description,
    tool_schema,
)

__all__ = [
    "MAX_OPERATIONS",
    "TEMI",
    "Operation",
    "SourceUnavailable",
    "ToolRegistry",
    "UnsafeAddress",
    "ParamReason",
    "is_internal_host",
    "safe_client",
    "add_source_tool",
    "assert_flat_schema",
    "tool_description",
    "tool_schema",
    "CodComune",
    "CodiceIstat",
    "Lat",
    "Lon",
    "PublicUrl",
    "Testo",
    "Limit",
    "source_fields",
]
