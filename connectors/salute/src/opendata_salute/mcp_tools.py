"""Lo strumento MCP ``salute``: le farmacie di un comune (Ministero della Salute, NSIS).

L'indirizzo della fonte è fisso (lo sceglie l'operatore con ``SALUTE_DOWNLOAD_HOST``): chi chiama non passa
indirizzi. Rischio di dimensione: la libreria scarica da sé il CSV delle farmacie con un client proprio, senza
tetto sul corpo (non accetta un client iniettato); l'indirizzo però è quello fisso del Ministero.
"""

from __future__ import annotations

from contextlib import AsyncExitStack
from typing import Any

import httpx
from mcp.server.mcpserver.exceptions import ToolError
from od_connectors_toolkit import CodComune, Operation, ToolRegistry, add_source_tool, source_fields
from pydantic import BaseModel, ConfigDict

from opendata_salute import fetch_farmacie_comune

__all__ = ["register_tools"]

LABEL = "Ministero della Salute (NSIS)"
E_SOURCE = "Il Ministero della Salute non ha risposto in modo utilizzabile."


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Farmacie(_Params):
    cod_comune: CodComune


async def _farmacie(params: BaseModel) -> dict[str, Any]:
    p: Farmacie = params  # type: ignore[assignment]
    try:
        out = await fetch_farmacie_comune(p.cod_comune)
    except (httpx.HTTPError, ValueError, OSError):
        raise ToolError(E_SOURCE) from None
    # ``out`` può venire dalla cache della libreria: non lo si modifica.
    return {**out, **source_fields(LABEL, out.get("source_url"), None)}


def register_tools(registry: ToolRegistry, stack: AsyncExitStack) -> None:
    add_source_tool(
        registry,
        name="salute",
        intro="Farmacie di un comune dall'anagrafe del Ministero della Salute (NSIS).",
        operations=[
            Operation("farmacie", "Farmacie attive di un comune, in totale e per tipologia.",
                      Farmacie, _farmacie),
        ],
        libraries=["opendata-salute"],
        accepts_urls=False,
        temi=["servizi"],
    )
