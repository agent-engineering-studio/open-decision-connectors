"""Lo strumento MCP ``census``: indicatori censuari di un comune (8milaCensus, censimento 2011).

L'indirizzo della fonte è fisso (lo sceglie l'operatore con ``OTTOMILACENSUS_BASE_URL``): chi chiama non passa
indirizzi. Rischio di dimensione: la libreria scarica da sé il CSV regionale con un client proprio, senza tetto
sul corpo (non accetta un client iniettato); l'indirizzo però è quello fisso dell'ISTAT, non scelto da chi chiama.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from typing import Annotated, Any, Literal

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

from opendata_census import (
    fetch_casa_comune,
    fetch_grado_istruzione_comune,
    fetch_lavoro_comune,
    fetch_welfare_comune,
)

__all__ = ["register_tools"]

LABEL = "8milaCensus (ISTAT), censimento 2011"
E_SOURCE = "8milaCensus non ha risposto in modo utilizzabile."
TEMI = ("casa", "istruzione", "lavoro", "welfare")


def _tema(value: Any) -> str:
    if not isinstance(value, str) or value.strip() not in TEMI:
        raise ParamReason("il tema è casa, istruzione, lavoro o welfare")
    return value.strip()


Tema = Annotated[Literal["casa", "istruzione", "lavoro", "welfare"], BeforeValidator(_tema)]


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Indicatori(_Params):
    cod_comune: CodComune
    tema: Tema = Field(description="Gruppo di indicatori: casa, istruzione, lavoro o welfare.")


def _fetchers() -> dict[str, Callable[..., Awaitable[dict[str, Any]]]]:
    # Letti al momento della chiamata, dal modulo: così si possono sostituire nei test.
    return {"casa": fetch_casa_comune, "istruzione": fetch_grado_istruzione_comune,
            "lavoro": fetch_lavoro_comune, "welfare": fetch_welfare_comune}


async def _indicatori(params: BaseModel) -> dict[str, Any]:
    p: Indicatori = params  # type: ignore[assignment]
    try:
        out = await _fetchers()[p.tema](p.cod_comune)
    except (httpx.HTTPError, ValueError, OSError):
        raise ToolError(E_SOURCE) from None
    # ``out`` può venire dalla cache della libreria: non lo si modifica.
    return {**out, **source_fields(LABEL, out.get("source_url"), None)}


def register_tools(registry: ToolRegistry, stack: AsyncExitStack) -> None:
    add_source_tool(
        registry,
        name="census",
        intro="Indicatori del censimento 2011 di un comune da 8milaCensus (ISTAT): condizioni abitative, "
              "istruzione, lavoro, welfare.",
        operations=[
            Operation("indicatori", "Indicatori del comune per tema (casa, istruzione, lavoro, welfare); dato del 2011.",
                      Indicatori, _indicatori),
        ],
        libraries=["opendata-census"],
        accepts_urls=False,
        temi=["popolazione"],
    )
