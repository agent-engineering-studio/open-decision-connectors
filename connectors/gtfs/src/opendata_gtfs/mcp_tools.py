"""Lo strumento MCP ``gtfs``: le fermate di un feed GTFS, da un indirizzo scelto da chi chiama.

Il feed è un ZIP scaricato da ``feed_url``: ogni richiesta passa da ``safe_client`` del toolkit (reti interne
rifiutate alla connessione, anche dopo un redirect) ed è letta con ``CappedClient`` (tetto ``MAX_ZIP_BYTES``
sul corpo, salti di redirect compresi). L'archivio poi si controlla prima di leggerlo (``parse_stops``: numero di
voci, dimensioni decompresse, nomi con ``..``) e si legge in streaming solo ``stops.txt``.
"""

from __future__ import annotations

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
    ToolRegistry,
    UnsafeAddress,
    add_source_tool,
    safe_client,
    source_fields,
)
from pydantic import BaseModel, ConfigDict

from opendata_gtfs import GtfsFeedError, fetch_stops

__all__ = ["register_tools"]

MAX_ZIP_BYTES = 20 * 1024 * 1024  # un feed regionale pesa qualche MB: oltre 20 MiB si rinuncia
TIMEOUT = 30.0
E_SOURCE = "Il feed GTFS non ha risposto in modo utilizzabile."
E_FEED = "Il feed GTFS non è valido o è troppo grande per essere letto."
E_INTERNAL = "L'indirizzo non può puntare a una rete interna."


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Fermate(_Params):
    feed_url: PublicUrl
    limit: Limit(1000, 200)


async def _fermate(params: BaseModel) -> dict[str, Any]:
    p: Fermate = params  # type: ignore[assignment]
    inner = safe_client(timeout=TIMEOUT, headers={"Accept": "application/zip,application/octet-stream,*/*;q=0.5"})
    try:
        stops = await fetch_stops(p.feed_url, client=CappedClient(inner, MAX_ZIP_BYTES))
    except UnsafeAddress:
        raise ToolError(E_INTERNAL) from None
    except GtfsFeedError:
        raise ToolError(E_FEED) from None
    except httpx.HTTPError:
        raise ToolError(E_SOURCE) from None
    finally:
        await inner.aclose()
    host = (urlsplit(p.feed_url).hostname or "")[:100]
    return {
        "totale": len(stops),
        "fermate": [{"stop_id": s.stop_id, "nome": s.name, "lat": s.lat, "lon": s.lon} for s in stops[: p.limit]],
        **source_fields(f"Feed GTFS ({host})", p.feed_url, None),
    }


def register_tools(registry: ToolRegistry, stack: AsyncExitStack) -> None:
    add_source_tool(
        registry,
        name="gtfs",
        intro="Le fermate del trasporto pubblico di un feed GTFS (archivio ZIP pubblicato da un ente).",
        operations=[
            Operation("fermate", "Elenca le fermate del feed (identificativo, nome, coordinate).", Fermate, _fermate),
        ],
        libraries=["opendata-gtfs"],
        accepts_urls=True,
        temi=["mobilita"],
    )
