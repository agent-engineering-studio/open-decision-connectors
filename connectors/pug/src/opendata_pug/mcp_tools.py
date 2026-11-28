"""Lo strumento MCP ``pug``: la zonizzazione urbanistica (PUG/PRG) di un comune pugliese, da dati.puglia.it.

Dei parametri di chi chiama, solo il nome del comune entra nella richiesta, e solo come valore del parametro di
ricerca ``q`` (mai nell'indirizzo): il portale è quello fisso del registro di ``opendata-ckan`` («puglia»).
L'indirizzo della risorsa GeoJSON, invece, lo scrive il portale nei metadati del dataset: perciò ogni richiesta
(ricerca, scarico, redirect) passa da ``safe_client`` del toolkit e ogni corpo è fermato da ``CappedClient``.
La libreria non distingue «non pubblicata» da «errore della fonte»: entrambi danno ``{"trovato": false}``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any

from od_connectors_toolkit import (
    CappedClient,
    Lat,
    Lon,
    Operation,
    Testo,
    ToolRegistry,
    add_source_tool,
    safe_client,
    source_fields,
)
from opendata_ckan.client import CkanClient
from opendata_ckan.portals import get_portal
from pydantic import BaseModel, ConfigDict

import opendata_pug
from opendata_pug.models import PugZoning

__all__ = ["register_tools"]

PORTAL_KEY = "puglia"
LABEL = "dati.puglia.it"
TIMEOUT = 20.0


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Zonizzazione(_Params):
    comune: Testo


class ZonaPunto(_Params):
    comune: Testo
    lat: Lat
    lon: Lon


def _portal_url() -> str:
    portal = get_portal(PORTAL_KEY)
    assert portal is not None  # il registro di opendata-ckan ha «puglia»
    return portal.base_url


@asynccontextmanager
async def _ckan() -> AsyncIterator[CkanClient]:
    inner = safe_client(timeout=TIMEOUT, headers={"Accept": "application/json"})
    try:
        async with CkanClient(client=CappedClient(inner)) as ckan:  # type: ignore[arg-type]
            yield ckan
    finally:
        await inner.aclose()


async def _load(comune: str) -> PugZoning | None:
    async with _ckan() as ckan:
        return await opendata_pug.fetch_zoning(comune_nome=comune, base_url=_portal_url(), client=ckan)


def _not_found() -> dict[str, Any]:
    return {"trovato": False, **source_fields(LABEL, _portal_url(), None)}


async def _zonizzazione(params: BaseModel) -> dict[str, Any]:
    p: Zonizzazione = params  # type: ignore[assignment]
    zoning = await _load(p.comune)
    if zoning is None:
        return _not_found()
    return {
        "trovato": True,
        **zoning.model_dump(exclude={"features"}),
        "numero_zone": len(zoning.features),
        **source_fields(LABEL, zoning.source_url, None),
    }


async def _zona_punto(params: BaseModel) -> dict[str, Any]:
    p: ZonaPunto = params  # type: ignore[assignment]
    zoning = await _load(p.comune)
    if zoning is None:
        return _not_found()
    return {
        "trovato": True,
        "zona": opendata_pug.zone_at(zoning, p.lat, p.lon),
        "zone_key": zoning.zone_key,
        "dataset_title": zoning.dataset_title,
        "licenza": zoning.licenza,
        **source_fields(LABEL, zoning.source_url, None),
    }


def register_tools(registry: ToolRegistry, stack: AsyncExitStack) -> None:
    add_source_tool(
        registry,
        name="pug",
        intro="La zonizzazione urbanistica (PUG/PRG) di un comune pugliese, letta dal vivo da dati.puglia.it.",
        operations=[
            Operation("zonizzazione", "Il dataset di zonizzazione del comune, senza le geometrie.",
                      Zonizzazione, _zonizzazione),
            Operation("zona_punto", "La zona omogenea del comune in cui cade un punto.", ZonaPunto, _zona_punto),
        ],
        libraries=["opendata-pug", "opendata-ckan", "opendata-osm"],
        accepts_urls=False,
        temi=["territorio"],
    )
