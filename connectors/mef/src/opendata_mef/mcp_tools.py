"""Lo strumento MCP ``mef``: redditi IRPEF dichiarati in un comune (MEF, Dipartimento delle Finanze).

L'indirizzo della fonte è fisso (lo sceglie l'operatore con ``MEF_REDDITI_BASE_URL``): chi chiama non passa
indirizzi. Rischio di dimensione: la libreria scarica da sé lo zip dell'anno con un client proprio, senza tetto
sul corpo né sulla decompressione (non accetta un client iniettato); l'indirizzo però è quello fisso del MEF.
"""

from __future__ import annotations

import zipfile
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

from opendata_mef import RedditiTooLarge, fetch_redditi_comune

__all__ = ["register_tools"]

LABEL = "MEF – Dipartimento delle Finanze"
E_SOURCE = "Il MEF non ha risposto in modo utilizzabile."
E_TOO_LARGE = "I dati del MEF sono troppo grandi per essere letti."


def _anno(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 2000 <= value <= 2100:
        raise ParamReason("l'anno va da 2000 a 2100")
    return value


Anno = Annotated[int, Field(ge=2000, le=2100), BeforeValidator(_anno)]


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Redditi(_Params):
    cod_comune: CodComune
    anno: Anno | None = Field(None, description="Anno d'imposta (2000-2100); se manca, il più recente pubblicato.")


async def _redditi(params: BaseModel) -> dict[str, Any]:
    p: Redditi = params  # type: ignore[assignment]
    try:
        out = await fetch_redditi_comune(p.cod_comune, anno=p.anno)
    except RedditiTooLarge:
        raise ToolError(E_TOO_LARGE) from None
    except (httpx.HTTPError, zipfile.BadZipFile, ValueError, OSError):
        raise ToolError(E_SOURCE) from None
    # ``out`` può venire dalla cache della libreria: non lo si modifica.
    return {**out, **source_fields(LABEL, out.get("source_url"), None)}


def register_tools(registry: ToolRegistry, stack: AsyncExitStack) -> None:
    add_source_tool(
        registry,
        name="mef",
        intro="Redditi IRPEF dichiarati in un comune dal Dipartimento delle Finanze del MEF.",
        operations=[
            Operation("redditi", "Contribuenti, reddito medio e fasce di reddito di un comune, per anno d'imposta.",
                      Redditi, _redditi),
        ],
        libraries=["opendata-mef"],
        accepts_urls=False,
        temi=["finanza-pubblica"],
    )
