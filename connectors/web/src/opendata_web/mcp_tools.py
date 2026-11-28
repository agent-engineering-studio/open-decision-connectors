"""Lo strumento MCP ``web``: ricerca sul web (SearXNG) e lettura di una pagina.

``leggi`` apre un indirizzo scelto da chi chiama: passa da ``safe_client`` del toolkit (redirect compresi) e il
corpo è fermato al tetto del toolkit. ``cerca`` invece parla col SearXNG dell'operatore (``SEARXNG_BASE_URL``,
spesso un nome interno alla rete): non è un indirizzo di chi chiama, quindi non passa da ``safe_client``
(rifiuterebbe la rete interna), ma il suo corpo ha lo stesso tetto.
"""

from __future__ import annotations

import os
from contextlib import AsyncExitStack
from typing import Any
from urllib.parse import urlsplit

import httpx
from mcp.server.mcpserver.exceptions import ToolError
from od_connectors_toolkit import (
    CappedClient,
    Limit,
    Operation,
    PublicUrl,
    Testo,
    ToolRegistry,
    UnsafeAddress,
    add_source_tool,
    safe_client,
    source_fields,
)
from pydantic import BaseModel, ConfigDict

from opendata_web import WebClient, WebSearchError

__all__ = ["register_tools"]

E_NOT_CONFIGURED = "La ricerca web non è configurata su questo server."
E_SEARCH = "La ricerca web non ha risposto in modo utilizzabile."
E_PAGE = "La pagina non è raggiungibile o ha risposto con un errore."
E_INTERNAL = "L'indirizzo non può puntare a una rete interna."
TIMEOUT = 20.0


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Cerca(_Params):
    testo: Testo
    limit: Limit(20, 8)


class Leggi(_Params):
    url: PublicUrl


def _is_http(url: Any) -> bool:
    if not isinstance(url, str):
        return False
    try:
        return urlsplit(url).scheme in ("http", "https")
    except ValueError:
        return False


async def _cerca(params: BaseModel) -> dict[str, Any]:
    p: Cerca = params  # type: ignore[assignment]
    base = os.environ.get("SEARXNG_BASE_URL", "").strip()
    if not base:
        raise ToolError(E_NOT_CONFIGURED)
    inner = httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True, trust_env=False,
                              headers={"Accept": "application/json"})
    try:
        async with WebClient(base_url=base, client=CappedClient(inner)) as c:  # type: ignore[arg-type]
            hits = await c.search(p.testo, max_results=p.limit)
    except WebSearchError:
        raise ToolError(E_SEARCH) from None
    finally:
        await inner.aclose()
    results = [
        {"titolo": h["title"], "url": h["url"], "estratto": h["snippet"], "data": h["date"], "motore": h["engine"]}
        for h in hits if _is_http(h.get("url"))
    ]
    return {"testo": p.testo, "risultati": results[: p.limit], **source_fields("Ricerca web (SearXNG)", None, None)}


async def _leggi(params: BaseModel) -> dict[str, Any]:
    p: Leggi = params  # type: ignore[assignment]
    inner = safe_client(timeout=TIMEOUT, headers={"Accept": "text/html,application/xhtml+xml,text/plain;q=0.8,*/*;q=0.5"})
    try:
        async with WebClient(client=CappedClient(inner)) as c:  # type: ignore[arg-type]
            page = await c.fetch(p.url)
    except WebSearchError as exc:
        raise ToolError(E_INTERNAL if isinstance(exc.__cause__, UnsafeAddress) else E_PAGE) from None
    finally:
        await inner.aclose()
    host = urlsplit(page["url"]).hostname or urlsplit(p.url).hostname or "sito web"
    return {"url": page["url"], "contenuto": page["content"], "troncato": page["truncated"],
            "dimensione_byte": page["size_bytes"], "tipo_contenuto": page["content_type"],
            **source_fields(host, page["url"], None)}


def register_tools(registry: ToolRegistry, stack: AsyncExitStack) -> None:
    add_source_tool(
        registry,
        name="web",
        intro="Il web aperto: cerca pagine su un argomento e ne legge il testo (per citare fonti istituzionali).",
        operations=[
            Operation("cerca", "Cerca pagine sul web per testo.", Cerca, _cerca),
            Operation("leggi", "Legge il testo di una pagina web, da un indirizzo pubblico.", Leggi, _leggi),
        ],
        libraries=["opendata-web"],
        accepts_urls=True,
        temi=["dati-aperti"],
    )
