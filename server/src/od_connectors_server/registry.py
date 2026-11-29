"""Quali strumenti ha il server: nome dello strumento → modulo che espone ``register_tools``."""

from __future__ import annotations

import importlib
from collections.abc import Callable, Mapping
from contextlib import AsyncExitStack

from od_connectors_toolkit import ToolRegistry

Register = Callable[[ToolRegistry, AsyncExitStack], None]

TOOL_MODULES: dict[str, str] = {
    "bdap": "opendata_bdap.mcp_tools", "cataloghi": "opendata_ckan.mcp_tools",
    "census": "opendata_census.mcp_tools", "centriditalia": "opendata_centriditalia.mcp_tools",
    "gtfs": "opendata_gtfs.mcp_tools", "statistiche": "opendata_sdmx.mcp_tools",
    "landscape": "opendata_landscape.mcp_tools", "mef": "opendata_mef.mcp_tools",
    "miur": "opendata_miur.mcp_tools", "opencoesione": "opendata_opencoesione.mcp_tools",
    "openpnrr": "opendata_openpnrr.mcp_tools", "osm": "opendata_osm.mcp_tools",
    "pug": "opendata_pug.mcp_tools", "salute": "opendata_salute.mcp_tools",
    "sinsir": "opendata_sin_sir.mcp_tools", "web": "opendata_web.mcp_tools",
    "wikidata": "opendata_wikidata.mcp_tools",
}

# I temi di ogni strumento (sezione 3 della specifica). Servono solo ai test e al README: il server non filtra.
TEMI_ATTESI: dict[str, set[str]] = {
    "dati-aperti": {"cataloghi", "web"}, "popolazione": {"statistiche", "census", "centriditalia", "wikidata"},
    "finanza-pubblica": {"bdap", "mef"}, "investimenti": {"opencoesione", "openpnrr"},
    "ambiente": {"sinsir"}, "territorio": {"osm", "pug", "landscape"}, "mobilita": {"gtfs"},
    "servizi": {"miur", "salute"},
}


def load_registrars(modules: Mapping[str, str] = TOOL_MODULES) -> dict[str, Register]:
    registrars: dict[str, Register] = {}
    for name, module_name in modules.items():
        module = importlib.import_module(module_name)
        register = getattr(module, "register_tools", None)
        if not callable(register):
            raise ImportError(f"il modulo {module_name} non espone register_tools (strumento {name})")
        registrars[name] = register
    return registrars
