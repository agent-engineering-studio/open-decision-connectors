"""Lo strumento MCP ``bdap``: il bilancio di un comune (movimenti SIOPE cumulati) dalla BDAP.

L'indirizzo della BDAP è fisso (lo sceglie l'operatore con ``BDAP_BASE_URL``): chi chiama non passa indirizzi.
"""

from __future__ import annotations

from contextlib import AsyncExitStack
from typing import Annotated, Any

import httpx
from mcp.server.mcpserver.exceptions import ToolError
from od_connectors_toolkit import (
    CodComune,
    Operation,
    ParamReason,
    ToolRegistry,
    add_source_tool,
    source_fields,
)
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from opendata_bdap import BdapError, fetch_bilancio_comune

__all__ = ["register_tools"]

LABEL = "BDAP – Ragioneria Generale dello Stato"
PAGE = "https://bdap-opendata.rgs.mef.gov.it/tema/151_bilanci-degli-enti-della-pubblica-amministrazione"
E_SOURCE = "La BDAP non ha risposto in modo utilizzabile."


def _anno(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 2000 <= value <= 2100:
        raise ParamReason("l'anno va da 2000 a 2100")
    return value


Anno = Annotated[int, Field(ge=2000, le=2100), BeforeValidator(_anno)]


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Bilancio(_Params):
    cod_comune: CodComune
    anno: Anno | None = Field(None, description="Anno del bilancio (2000-2100); se manca, il più recente.")


async def _bilancio(params: BaseModel) -> dict[str, Any]:
    p: Bilancio = params  # type: ignore[assignment]
    try:
        out = await fetch_bilancio_comune(p.cod_comune, anno=p.anno)
    except (BdapError, httpx.HTTPError):
        raise ToolError(E_SOURCE) from None
    # ``out`` può venire dalla cache della libreria: non lo si modifica.
    return {**out, **source_fields(LABEL, out.get("source_url") or PAGE, None)}


def register_tools(registry: ToolRegistry, stack: AsyncExitStack) -> None:
    add_source_tool(
        registry,
        name="bdap",
        intro="Bilancio di un comune dalla BDAP (SIOPE): entrate e spese cumulate per titolo di bilancio.",
        operations=[
            Operation("bilancio", "Entrate e spese per titolo di un comune, con l'anno più recente disponibile.",
                      Bilancio, _bilancio),
        ],
        libraries=["opendata-bdap"],
        accepts_urls=False,
        temi=["finanza-pubblica"],
    )
