"""Lo strumento MCP ``opencoesione``: progetti finanziati dalla politica di coesione, per territorio.

L'indirizzo dell'API è fisso (lo sceglie l'operatore con ``OPENCOESIONE_BASE_URL``): chi chiama non passa
indirizzi. I totali vengono dall'API, non dalla base locale.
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

from opendata_opencoesione import OpenCoesioneClient, OpenCoesioneError

__all__ = ["register_tools"]

LABEL = "OpenCoesione"
E_SOURCE = "OpenCoesione non ha risposto in modo utilizzabile."
E_TERRITORY = "Territorio non trovato in OpenCoesione."
E_PROJECT = "Progetto non trovato: controlla il CLP con l'operazione «cerca»."
E_TEMA = "Tema non riconosciuto da OpenCoesione: «{tema}»."
PROJECT_PAGE = "https://opencoesione.gov.it/it/progetti/{clp}/"
_CLP = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$")
_TEMA = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,59}$")


def _matching(pattern: re.Pattern[str], reason: str):
    def check(value: Any) -> str:
        if not isinstance(value, str) or not pattern.fullmatch(value.strip()):
            raise ParamReason(reason)
        return value.strip()

    return check


Clp = Annotated[str, Field(min_length=1, max_length=40),
                BeforeValidator(_matching(_CLP, "serve il CLP di un progetto (lettere, cifre, - _)"))]
Tema = Annotated[str, Field(min_length=1, max_length=60),
                 BeforeValidator(_matching(_TEMA, "serve il nome di un tema (lettere, cifre, spazio, - _)"))]


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Cerca(_Params):
    codice_istat: CodiceIstat
    tema: Tema | None = Field(None, description="Tema, ad esempio «energia» o «cultura-e-turismo».")
    limit: Limit(50, 20)


class Dettaglio(_Params):
    clp: Clp


class Totali(_Params):
    codice_istat: CodiceIstat


def _territorio(codice: str) -> dict[str, str]:
    """L'argomento della libreria per un codice di 6 (comune), 3 (provincia) o 2 cifre (regione)."""
    if len(codice) == 6:
        return {"cod_comune": codice}
    if len(codice) == 3:
        return {"cod_provincia": codice}
    return {"cod_regione": codice}


def _failure(exc: Exception) -> ToolError:
    """Il messaggio per chi chiama: fisso, mai il testo scritto dalla libreria o dalla fonte."""
    message = str(exc)
    if message.startswith("Nessun territorio"):
        return ToolError(E_TERRITORY)
    return ToolError(E_SOURCE)


async def _cerca(params: BaseModel) -> dict[str, Any]:
    p: Cerca = params  # type: ignore[assignment]
    try:
        async with OpenCoesioneClient() as c:
            filters = {"tema": p.tema} if p.tema else {}
            out = await c.search_projects(**_territorio(p.codice_istat), **filters, limit=p.limit)
    except ValueError:
        if p.tema:  # il tema è l'unico testo libero: la libreria lo rifiuta se non è nell'elenco
            raise ToolError(E_TEMA.format(tema=p.tema)) from None
        raise
    except (OpenCoesioneError, httpx.HTTPError) as exc:
        raise _failure(exc) from None
    return {"totale": out.get("total"), "ha_altri": bool(out.get("has_more")), "risultati": out.get("results") or [],
            "licenza": out.get("licenza"), **source_fields(LABEL, out.get("source_url"), None)}


async def _dettaglio(params: BaseModel) -> dict[str, Any]:
    p: Dettaglio = params  # type: ignore[assignment]
    try:
        async with OpenCoesioneClient() as c:
            out = await c.get_project(p.clp)
    except OpenCoesioneError as exc:
        if str(exc).startswith("Not found"):
            raise ToolError(E_PROJECT) from None
        raise ToolError(E_SOURCE) from None
    except httpx.HTTPError:
        raise ToolError(E_SOURCE) from None
    project = {k: v for k, v in out.items() if k not in ("source_url", "licenza")}
    return {"progetto": project, "licenza": out.get("licenza"),
            **source_fields(LABEL, PROJECT_PAGE.format(clp=p.clp.lower()), None)}


async def _totali(params: BaseModel) -> dict[str, Any]:
    p: Totali = params  # type: ignore[assignment]
    try:
        async with OpenCoesioneClient() as c:
            out = await c.territorial_aggregates(**_territorio(p.codice_istat))
    except (OpenCoesioneError, httpx.HTTPError) as exc:
        raise _failure(exc) from None
    body = {k: v for k, v in out.items() if k not in ("source_url", "licenza")}
    return {**body, "licenza": out.get("licenza"), **source_fields(LABEL, out.get("source_url"), None)}


def register_tools(registry: ToolRegistry, stack: AsyncExitStack) -> None:
    add_source_tool(
        registry,
        name="opencoesione",
        intro="Progetti della politica di coesione da OpenCoesione: ricerca per territorio e tema, scheda di un "
              "progetto, totali di un territorio.",
        operations=[
            Operation("cerca", "Progetti di un comune, provincia o regione (dal codice ISTAT), anche per tema.",
                      Cerca, _cerca),
            Operation("dettaglio", "Scheda di un progetto dal CLP: finanziamenti, pagamenti, fasi.", Dettaglio,
                      _dettaglio),
            Operation("totali", "Costo pubblico, pagamenti e progetti di un territorio, per stato, tema e anno.",
                      Totali, _totali),
        ],
        libraries=["opendata-opencoesione"],
        accepts_urls=False,
        temi=["investimenti"],
    )
