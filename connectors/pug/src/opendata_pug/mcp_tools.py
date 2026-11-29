"""Lo strumento MCP ``pug``: la zonizzazione urbanistica (PUG/PRG) di un comune pugliese, da dati.puglia.it.

Dei parametri di chi chiama, solo il nome del comune entra nella richiesta, e solo come valore del parametro di
ricerca ``q`` (mai nell'indirizzo): il portale è quello fisso del registro di ``opendata-ckan`` («puglia»).
L'indirizzo della risorsa GeoJSON, invece, lo scrive il portale nei metadati del dataset: perciò ogni richiesta
(ricerca, scarico, redirect) passa da ``safe_client`` del toolkit e ogni corpo è fermato da ``CappedClient``.
La libreria non distingue «non pubblicata» da «errore della fonte»: entrambi danno ``{"trovato": false}``.
Un GeoJSON più grande di ``MAX_GEOJSON_BYTES`` (20 MiB, i file veri dei comuni sono di qualche MB) non si scarica
e si dichiara come tale («trovato ma troppo grande»), non come «non pubblicato». All'agente tornano sempre e
solo il riassunto o la zona del punto, mai le geometrie.
"""

from __future__ import annotations

from contextlib import AsyncExitStack
from typing import Any

from od_connectors_toolkit import (
    BodyTooLarge,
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
MAX_GEOJSON_BYTES = 20 * 1024 * 1024  # tetto di scarico del GeoJSON (il predefinito del client CKAN è 512 KB)
MOTIVO_TROPPO_GRANDE = "dataset trovato ma troppo grande per essere letto"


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


class _Watched:
    """Il client col tetto, che ricorda se una risposta lo ha superato (la libreria poi la tratta come «assente»)."""

    def __init__(self, inner: Any) -> None:
        self._capped = CappedClient(inner, MAX_GEOJSON_BYTES)
        self.too_large = False

    async def get(self, url: str, **kwargs: Any) -> Any:
        try:
            return await self._capped.get(url, **kwargs)
        except BodyTooLarge:
            self.too_large = True
            raise


class _TooLarge(Exception):
    pass


async def _load(comune: str) -> PugZoning | None:
    inner = safe_client(timeout=TIMEOUT, headers={"Accept": "application/json"})
    watched = _Watched(inner)
    try:
        async with CkanClient(client=watched) as ckan:  # type: ignore[arg-type]
            zoning = await opendata_pug.fetch_zoning(
                comune_nome=comune, base_url=_portal_url(), client=ckan, max_bytes=MAX_GEOJSON_BYTES)
    finally:
        await inner.aclose()
    if zoning is None and watched.too_large:
        raise _TooLarge
    return zoning


def _not_found(motivo: str | None = None) -> dict[str, Any]:
    extra = {"motivo": motivo} if motivo else {}
    return {"trovato": False, **extra, **source_fields(LABEL, _portal_url(), None)}


async def _zonizzazione(params: BaseModel) -> dict[str, Any]:
    p: Zonizzazione = params  # type: ignore[assignment]
    try:
        zoning = await _load(p.comune)
    except _TooLarge:
        return _not_found(MOTIVO_TROPPO_GRANDE)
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
    try:
        zoning = await _load(p.comune)
    except _TooLarge:
        return _not_found(MOTIVO_TROPPO_GRANDE)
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
