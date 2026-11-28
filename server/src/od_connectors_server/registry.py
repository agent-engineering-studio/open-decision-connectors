"""Quali strumenti ha il server: nome dello strumento → modulo che espone ``register_tools``."""

from __future__ import annotations

import importlib
from collections.abc import Callable, Mapping
from contextlib import AsyncExitStack
from typing import Any

from mcp.server.mcpserver import MCPServer

Register = Callable[[MCPServer[Any], AsyncExitStack], None]

TOOL_MODULES: dict[str, str] = {}  # lo riempie il Task 9


def load_registrars(modules: Mapping[str, str] = TOOL_MODULES) -> dict[str, Register]:
    registrars: dict[str, Register] = {}
    for name, module_name in modules.items():
        module = importlib.import_module(module_name)
        register = getattr(module, "register_tools", None)
        if not callable(register):
            raise ImportError(f"il modulo {module_name} non espone register_tools (strumento {name})")
        registrars[name] = register
    return registrars
