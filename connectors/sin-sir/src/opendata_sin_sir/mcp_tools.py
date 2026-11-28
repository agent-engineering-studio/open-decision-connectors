"""Lo strumento MCP ``sinsir``: siti contaminati e procedimenti di bonifica (ISPRA MOSAICO).

L'indirizzo del servizio è fisso (lo sceglie l'operatore con ``MOSAICO_FEATURESERVER_URL``): chi chiama passa solo
coordinate e il codice a 6 cifre del comune. La libreria scarica con un client proprio, senza il tetto sul corpo
(non accetta un client iniettato); il rischio è limitato perché l'indirizzo non lo sceglie chi chiama.
"""

from __future__ import annotations

from contextlib import AsyncExitStack
from typing import Any

import httpx
from mcp.server.mcpserver.exceptions import ToolError
from od_connectors_toolkit import CodComune, Lat, Lon, Operation, ToolRegistry, add_source_tool, source_fields
from pydantic import BaseModel, ConfigDict

from opendata_sin_sir import client as sin_sir_client

__all__ = ["register_tools"]

LABEL = "ISPRA MOSAICO"
E_SOURCE = "ISPRA MOSAICO non ha risposto in modo utilizzabile."


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Contaminazione(_Params):
    lat: Lat
    lon: Lon
    cod_comune: CodComune


class Procedimenti(_Params):
    cod_comune: CodComune


def _source() -> dict[str, Any]:
    # Letto dal modulo al momento della chiamata: segue ``MOSAICO_FEATURESERVER_URL``.
    return source_fields(LABEL, sin_sir_client.FEATURESERVER, None)


async def _contaminazione(params: BaseModel) -> dict[str, Any]:
    p: Contaminazione = params  # type: ignore[assignment]
    async with sin_sir_client.SinSirClient() as c:
        info = await c.contamination_at(p.lat, p.lon, p.cod_comune)
    if info is None:
        return {"interrogabile": False, **_source()}
    return {"interrogabile": True, **info.model_dump(exclude={"source_url"}), **_source()}


async def _procedimenti(params: BaseModel) -> dict[str, Any]:
    p: Procedimenti = params  # type: ignore[assignment]
    try:
        async with sin_sir_client.SinSirClient() as c:
            totale, contaminati = await c.procedimenti_comune(p.cod_comune)
    except (httpx.HTTPError, ValueError, KeyError):
        raise ToolError(E_SOURCE) from None
    return {"totale": totale, "contaminati": contaminati, **_source()}


def register_tools(registry: ToolRegistry, stack: AsyncExitStack) -> None:
    add_source_tool(
        registry,
        name="sinsir",
        intro="Siti contaminati e bonifiche da ISPRA MOSAICO: siti di interesse nazionale e procedimenti nel comune.",
        operations=[
            Operation("contaminazione", "Stato di contaminazione di un punto (SIN) e del suo comune (procedimenti).",
                      Contaminazione, _contaminazione),
            Operation("procedimenti", "Procedimenti di bonifica del comune: totale e in stato contaminato.",
                      Procedimenti, _procedimenti),
        ],
        libraries=["opendata-sin-sir"],
        accepts_urls=False,
        temi=["ambiente"],
    )
