"""Lo strumento MCP ``openpnrr``: i progetti del PNRR (openpolis), per territorio.

L'indirizzo dell'API è fisso (lo sceglie l'operatore con ``OPENPNRR_BASE_URL``): chi chiama non passa indirizzi.
"""

from __future__ import annotations

from contextlib import AsyncExitStack
from typing import Annotated, Any

import httpx
from mcp.server.mcpserver.exceptions import ToolError
from od_connectors_toolkit import (
    CodiceIstat,
    Limit,
    Operation,
    ParamReason,
    Testo,
    ToolRegistry,
    add_source_tool,
    source_fields,
)
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from opendata_openpnrr import LICENZA, OpenPnrrClient, OpenPnrrError

__all__ = ["register_tools"]

LABEL = "OpenPNRR (openpolis)"
PAGE = "https://openpnrr.it/"
E_SOURCE = "OpenPNRR non ha risposto in modo utilizzabile."
E_PROJECT = "Progetto non trovato: controlla l'id con l'operazione «cerca»."
NOTE_TERRITORY = "Territorio non trovato in OpenPNRR."


def _progetto_id(value: Any) -> str:
    reason = "serve l'id numerico di un progetto"
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ParamReason(reason)
    text = str(value).strip()
    if not text.isascii() or not text.isdigit() or not 1 <= len(text) <= 12:
        raise ParamReason(reason)
    return text


ProgettoId = Annotated[str, Field(min_length=1, max_length=12, pattern=r"^\d+$"),
                       BeforeValidator(_progetto_id)]


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Cerca(_Params):
    codice_istat: CodiceIstat
    testo: Testo | None = Field(None, description="Testo da cercare nella descrizione dei progetti.")
    limit: Limit(50, 20)


class Dettaglio(_Params):
    progetto_id: ProgettoId


async def _cerca(params: BaseModel) -> dict[str, Any]:
    p: Cerca = params  # type: ignore[assignment]
    try:
        async with OpenPnrrClient() as c:
            territorio = await c.resolve_territorio(istat_id=p.codice_istat)
            if territorio is None:
                return {"progetti": [], "nota": NOTE_TERRITORY, "licenza": LICENZA,
                        **source_fields(LABEL, PAGE, None)}
            out = await c.search_progetti(territori=territorio.id, descrizione=p.testo, limit=p.limit)
    except (OpenPnrrError, httpx.HTTPError):
        raise ToolError(E_SOURCE) from None
    return {"territorio": territorio.model_dump(), "totale": out.get("total"),
            "ha_altri": bool(out.get("has_more")), "progetti": out.get("results") or [],
            "licenza": out.get("licenza") or LICENZA, **source_fields(LABEL, out.get("source_url"), None)}


async def _dettaglio(params: BaseModel) -> dict[str, Any]:
    p: Dettaglio = params  # type: ignore[assignment]
    try:
        async with OpenPnrrClient() as c:
            out = await c.get_progetto(p.progetto_id)
    except OpenPnrrError as exc:
        if str(exc).startswith("Not found"):
            raise ToolError(E_PROJECT) from None
        raise ToolError(E_SOURCE) from None
    except httpx.HTTPError:
        raise ToolError(E_SOURCE) from None
    project = {k: v for k, v in out.items() if k not in ("source_url", "licenza")}
    return {"progetto": project, "licenza": out.get("licenza") or LICENZA,
            **source_fields(LABEL, out.get("source_url"), None)}


def register_tools(registry: ToolRegistry, stack: AsyncExitStack) -> None:
    add_source_tool(
        registry,
        name="openpnrr",
        intro="Progetti finanziati dal PNRR da OpenPNRR (openpolis): ricerca per territorio e scheda di un progetto.",
        operations=[
            Operation("cerca", "Progetti PNRR di un comune, provincia o regione (dal codice ISTAT), anche per testo.",
                      Cerca, _cerca),
            Operation("dettaglio", "Scheda di un progetto PNRR: finanziamenti, pagamenti, fasi.", Dettaglio,
                      _dettaglio),
        ],
        libraries=["opendata-openpnrr"],
        accepts_urls=False,
        temi=["investimenti"],
    )
