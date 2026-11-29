"""Lo strumento MCP ``miur``: le scuole di un comune (anagrafe delle scuole, Ministero dell'Istruzione).

L'indirizzo della fonte è fisso (lo sceglie l'operatore con la variabile della libreria): chi chiama non passa
indirizzi. Rischio di dimensione: la libreria scarica da sé i CSV dell'anagrafe con un client proprio, senza
tetto sul corpo (non accetta un client iniettato); l'indirizzo però è quello fisso del Ministero.
"""

from __future__ import annotations

from contextlib import AsyncExitStack
from typing import Any

import httpx
from mcp.server.mcpserver.exceptions import ToolError
from od_connectors_toolkit import CodComune, Operation, ToolRegistry, add_source_tool, source_fields
from pydantic import BaseModel, ConfigDict

from opendata_miur import fetch_scuole_comune

__all__ = ["register_tools"]

LABEL = "Ministero dell'Istruzione – dati della scuola"
E_SOURCE = "Il Ministero dell'Istruzione non ha risposto in modo utilizzabile."


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Scuole(_Params):
    cod_comune: CodComune


async def _scuole(params: BaseModel) -> dict[str, Any]:
    p: Scuole = params  # type: ignore[assignment]
    try:
        out = await fetch_scuole_comune(p.cod_comune)
    except (httpx.HTTPError, ValueError, OSError):
        raise ToolError(E_SOURCE) from None
    # ``out`` può venire dalla cache della libreria: non lo si modifica.
    return {**out, **source_fields(LABEL, out.get("source_url"), None)}


def register_tools(registry: ToolRegistry, stack: AsyncExitStack) -> None:
    add_source_tool(
        registry,
        name="miur",
        intro="Scuole di un comune dall'anagrafe del Ministero dell'Istruzione (statali e paritarie).",
        operations=[
            Operation("scuole", "Plessi scolastici di un comune, per ordine di scuola.",
                      Scuole, _scuole),
        ],
        libraries=["opendata-miur"],
        accepts_urls=False,
        temi=["servizi"],
    )
