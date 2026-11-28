"""Lo strumento MCP ``centriditalia``: i centri di accoglienza (Centri d'Italia, openpolis).

I dati vengono da un mirror locale dei CSV dell'indirizzo fisso scelto dalla libreria: chi chiama non passa
indirizzi. Si espongono solo dati aggregati per centro.
"""

from __future__ import annotations

import re
from contextlib import AsyncExitStack
from typing import Annotated, Any

import httpx
from mcp.server.mcpserver.exceptions import ToolError
from od_connectors_toolkit import (
    CodiceIstat,
    Limit,
    Operation,
    ParamReason,
    ToolRegistry,
    add_source_tool,
    source_fields,
)
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from opendata_centriditalia import LICENZA, CentriDItaliaClient, CentriDItaliaError

__all__ = ["register_tools"]

LABEL = "Centri d'Italia (openpolis)"
E_SOURCE = "Centri d'Italia non ha risposto in modo utilizzabile."
_CENTRO_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$")


def _centro_id(value: Any) -> str:
    reason = "serve l'identificativo di un centro (lettere, cifre, - _)"
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ParamReason(reason)
    text = str(value).strip()
    if not _CENTRO_ID.fullmatch(text):
        raise ParamReason(reason)
    return text


CentroId = Annotated[str, Field(min_length=1, max_length=40), BeforeValidator(_centro_id)]


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Cerca(_Params):
    codice_istat: CodiceIstat
    limit: Limit(50, 20)


class Dettaglio(_Params):
    centro_id: CentroId


class Accoglienza(_Params):
    codice_istat: CodiceIstat


def _territorio(codice: str) -> tuple[str, dict[str, str]]:
    """Il livello e l'argomento della libreria per un codice di 6 (comune), 3 (provincia) o 2 cifre (regione)."""
    if len(codice) == 6:
        return "comune", {"comune_codice_istat": codice}
    if len(codice) == 3:
        return "provincia", {"provincia_cm_codice_istat": codice}
    return "regione", {"regione_codice_istat": codice}


def _fields(out: dict[str, Any]) -> dict[str, Any]:
    return {"licenza": out.get("licenza") or LICENZA, "aggiornamento_mirror": out.get("refreshed_at"),
            **source_fields(LABEL, out.get("source_url"), None)}


async def _cerca(params: BaseModel) -> dict[str, Any]:
    p: Cerca = params  # type: ignore[assignment]
    livello, kwargs = _territorio(p.codice_istat)
    try:
        async with CentriDItaliaClient() as c:
            out = await c.search_centri(limit=p.limit, **kwargs)
    except (CentriDItaliaError, httpx.HTTPError):
        raise ToolError(E_SOURCE) from None
    rows = out.get("results") or []
    return {"livello": livello, "conteggio": len(rows), "ha_altri": bool(out.get("has_more")),
            "risultati": rows, **_fields(out)}


async def _dettaglio(params: BaseModel) -> dict[str, Any]:
    p: Dettaglio = params  # type: ignore[assignment]
    try:
        async with CentriDItaliaClient() as c:
            out = await c.get_centro(p.centro_id)
    except (CentriDItaliaError, httpx.HTTPError):
        raise ToolError(E_SOURCE) from None
    rows = out.get("results") or []
    if not rows:
        raise ToolError("Centro non trovato: controlla l'identificativo con l'operazione «cerca».")
    return {"centro_id": p.centro_id, "osservazioni": rows, **_fields(out)}


async def _accoglienza(params: BaseModel) -> dict[str, Any]:
    p: Accoglienza = params  # type: ignore[assignment]
    livello, kwargs = _territorio(p.codice_istat)
    try:
        async with CentriDItaliaClient() as c:
            out = await c.territorio_aggregate(**kwargs)
    except (CentriDItaliaError, httpx.HTTPError):
        raise ToolError(E_SOURCE) from None
    return {"livello": livello, "codice_istat": p.codice_istat, "aggregato": out.get("aggregato") or {},
            **_fields(out)}


def register_tools(registry: ToolRegistry, stack: AsyncExitStack) -> None:
    add_source_tool(
        registry,
        name="centriditalia",
        intro="Centri di accoglienza (CAS, CPA, hotspot) da Centri d'Italia: elenco, serie di un centro, profilo "
              "di un territorio.",
        operations=[
            Operation("cerca", "Centri di un comune, provincia o regione (dal codice ISTAT), più recenti prima.",
                      Cerca, _cerca),
            Operation("dettaglio", "Serie delle rilevazioni di un centro: capienza, presenze, costo, ente.",
                      Dettaglio, _dettaglio),
            Operation("accoglienza", "Profilo di un territorio: capienza, presenze e costo medio giornaliero.",
                      Accoglienza, _accoglienza),
        ],
        libraries=["opendata-centriditalia"],
        accepts_urls=False,
        temi=["popolazione"],
    )
