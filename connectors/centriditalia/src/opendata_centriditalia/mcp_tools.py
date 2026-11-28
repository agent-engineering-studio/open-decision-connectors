"""Lo strumento MCP ``centriditalia``: i centri di accoglienza (Centri d'Italia, openpolis).

I dati vengono da un mirror locale dei CSV dell'indirizzo fisso scelto dalla libreria: chi chiama non passa
indirizzi. Si espongono solo dati aggregati per centro.

Il mirror (circa 20 MB) non si costruisce dentro una chiamata: all'avvio del server parte un lavoro in
background (``registry.on_startup``) che lo scarica; finché non c'è, lo strumento risponde «dati in
preparazione». Se il rinnovo fallisce e il mirror manca ancora, dice che la fonte non è disponibile e
riprova alla chiamata successiva dopo una pausa che raddoppia a ogni fallimento (da 5 minuti a un'ora).
Un mirror scaduto si serve com'è mentre si rinnova, e se il rinnovo fallisce resta quello
vecchio. Il percorso del file si sceglie con ``CENTRIDITALIA_DB_PATH`` (in compose va su un volume).
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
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

log = logging.getLogger("opendata-centriditalia.tools")
RETRY_SECONDS = 300  # dopo un rinnovo fallito si aspetta prima di riprovare; a ogni fallimento il doppio
MAX_RETRY_SECONDS = 3600
E_PREPARING = "Dati in preparazione, riprova tra poco."
E_UNAVAILABLE = "Dati non disponibili: la fonte non risponde."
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


class _Warmup:
    """Il rinnovo del mirror in background: uno solo alla volta, e dopo un fallimento una pausa."""

    def __init__(self) -> None:
        self.task: asyncio.Task[None] | None = None
        self.retry_at = 0.0
        self.failures = 0  # rinnovi falliti di fila: finché c'è un fallimento e il mirror manca, la fonte non risponde

    def kick(self) -> None:
        if (self.task is not None and not self.task.done()) or time.monotonic() < self.retry_at:
            return
        self.task = asyncio.get_running_loop().create_task(self._run())

    async def run_once(self) -> None:
        """Avvia il rinnovo (se serve) e lo attende: chi lo attende, annullato, annulla anche il rinnovo."""
        self.kick()
        if self.task is not None:
            await self.task

    def cancel(self) -> None:
        if self.task is not None and not self.task.done():
            self.task.cancel()

    async def _run(self) -> None:
        try:
            async with CentriDItaliaClient() as c:
                await c.ensure_ready()
                ok = c.mirror_state() == "fresh"
        except Exception as exc:  # il lavoro non deve mai far cadere il server
            log.warning("Mirror di Centri d'Italia non pronto: %s", type(exc).__name__)
            ok = False
        if ok:
            self.failures = 0
        else:
            self.retry_at = time.monotonic() + min(RETRY_SECONDS * 2**self.failures, MAX_RETRY_SECONDS)
            self.failures += 1


_warmup = _Warmup()


async def _start_warmup() -> None:
    """Il lavoro di avvio possiede il rinnovo: il server lo avvia in background e lo annulla allo spegnimento.

    Resta in vita anche dopo il primo rinnovo, così allo spegnimento ferma pure quelli avviati dalle chiamate.
    """
    try:
        await _warmup.run_once()
        await asyncio.Event().wait()
    finally:
        _warmup.cancel()


def _client() -> CentriDItaliaClient:
    """Un client che non scarica mai: se il mirror manca risponde «in preparazione», se è scaduto lo rinnova a parte."""
    client = CentriDItaliaClient(offline=True)
    state = client.mirror_state()
    if state != "fresh":
        _warmup.kick()
    if state == "missing":
        raise ToolError(E_UNAVAILABLE if _warmup.failures else E_PREPARING)
    return client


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
        async with _client() as c:
            out = await c.search_centri(limit=p.limit, **kwargs)
    except (CentriDItaliaError, httpx.HTTPError):
        raise ToolError(E_SOURCE) from None
    rows = out.get("results") or []
    return {"livello": livello, "conteggio": len(rows), "ha_altri": bool(out.get("has_more")),
            "risultati": rows, **_fields(out)}


async def _dettaglio(params: BaseModel) -> dict[str, Any]:
    p: Dettaglio = params  # type: ignore[assignment]
    try:
        async with _client() as c:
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
        async with _client() as c:
            out = await c.territorio_aggregate(**kwargs)
    except (CentriDItaliaError, httpx.HTTPError):
        raise ToolError(E_SOURCE) from None
    return {"livello": livello, "codice_istat": p.codice_istat, "aggregato": out.get("aggregato") or {},
            **_fields(out)}


def register_tools(registry: ToolRegistry, stack: AsyncExitStack) -> None:
    registry.on_startup(_start_warmup)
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
