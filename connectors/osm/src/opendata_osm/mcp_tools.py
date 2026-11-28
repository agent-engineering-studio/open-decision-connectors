"""Lo strumento MCP ``osm``: ricerca di luoghi, elementi OpenStreetMap e profili di un'area.

Gli indirizzi di Nominatim e Overpass sono fissi (li sceglie l'operatore con ``NOMINATIM_URL`` e
``OVERPASS_URL``): chi chiama passa solo testo e coordinate, mai indirizzi.
"""

from __future__ import annotations

from contextlib import AsyncExitStack
from typing import Annotated, Any, Literal

import httpx
from mcp.server.mcpserver.exceptions import ToolError
from od_connectors_toolkit import (
    Lat,
    Limit,
    Lon,
    Operation,
    ParamReason,
    Testo,
    ToolRegistry,
    add_source_tool,
    source_fields,
)
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from opendata_osm import client as osm_client
from opendata_osm import zones

__all__ = ["register_tools"]

LABEL = "OpenStreetMap (ODbL)"
SITE = "https://www.openstreetmap.org"
E_SOURCE = "OpenStreetMap non ha risposto in modo utilizzabile."
LANDMARKS = 25
RAGGIO_DEFAULT = 1500


def _osm_id(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 2**53:
        raise ParamReason("serve l'id numerico di un elemento OpenStreetMap")
    return value


def _raggio(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 100 <= value <= 5000:
        raise ParamReason("il raggio va da 100 a 5000 metri")
    return value


OsmId = Annotated[int, Field(ge=1, le=2**53), BeforeValidator(_osm_id)]
Raggio = Annotated[int, Field(ge=100, le=5000), BeforeValidator(_raggio)]


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Cerca(_Params):
    testo: Testo
    limit: Limit(10, 5)


class Dettaglio(_Params):
    osm_type: Literal["node", "way", "relation"]
    osm_id: OsmId


class Profilo(_Params):
    lat: Lat
    lon: Lon
    tipo: Literal["commerciale", "turistico", "trasporti"]
    raggio_m: Raggio = Field(RAGGIO_DEFAULT, description="Raggio in metri (100-5000).")


def _element_url(osm_type: Any, osm_id: Any) -> str:
    return f"{SITE}/{osm_type}/{osm_id}"


async def _cerca(params: BaseModel) -> dict[str, Any]:
    p: Cerca = params  # type: ignore[assignment]
    try:
        found = await osm_client.geocode(p.testo, limit=p.limit)
    except httpx.HTTPError:
        raise ToolError(E_SOURCE) from None
    results = []
    for r in found:
        url = _element_url(r["osm_type"], r["osm_id"]) if r.get("osm_type") and r.get("osm_id") else None
        results.append({
            "nome": r.get("display_name"), "lat": float(r["lat"]), "lon": float(r["lon"]),
            "tipo": r.get("type"), "classe": r.get("class"), "importanza": r.get("importance"),
            "bbox": r.get("boundingbox"), "indirizzo": r.get("address", {}),
            "osm_type": r.get("osm_type"), "osm_id": r.get("osm_id"), "url": url,
        })
    first = next((r["url"] for r in results if r["url"]), SITE + "/")
    return {"conteggio": len(results), "risultati": results, **source_fields(LABEL, first, None)}


async def _dettaglio(params: BaseModel) -> dict[str, Any]:
    p: Dettaglio = params  # type: ignore[assignment]
    try:
        feature = await zones.get_zone(p.osm_type, p.osm_id)
    except (httpx.HTTPError, osm_client.OverpassError):
        raise ToolError(E_SOURCE) from None
    if feature is None:
        raise ToolError(f"Elemento OpenStreetMap non trovato: {p.osm_type}/{p.osm_id}.")
    props = feature.get("properties") or {}
    return {"feature": feature, "nome": props.get("name"),
            **source_fields(LABEL, _element_url(p.osm_type, p.osm_id), None)}


async def _profilo(params: BaseModel) -> dict[str, Any]:
    p: Profilo = params  # type: ignore[assignment]
    around = (p.lat, p.lon, p.raggio_m)
    extra: dict[str, Any] = {}
    try:
        if p.tipo == "commerciale":
            counts = dict(await osm_client.overpass_commercial_counts(around=around))
            total = counts.pop("totale", 0)
            zoom = 15
        elif p.tipo == "turistico":
            counts = dict(await osm_client.overpass_tourism_counts(around=around))
            half = p.raggio_m / 111_320  # gradi per metro (latitudine): riquadro grezzo per i poli
            poli = await osm_client.overpass_tourism_landmarks(
                bbox=(p.lat - half, p.lon - half, p.lat + half, p.lon + half), limit=LANDMARKS)
            total = counts.pop("totale", 0)
            ricettivita = counts.get("ricettivita", 0)
            extra = {"poli": poli, "totale_ricettivita": ricettivita,
                     "totale_culturale": total - ricettivita if total >= ricettivita else total}
            zoom = 13
        else:
            counts = dict(await osm_client.overpass_transport_counts(around=around))
            total = counts.pop("totale", 0)
            extra = {"ha_stazione_treno": counts.get("stazioni_treno", 0) > 0}
            zoom = 13
    except (httpx.HTTPError, osm_client.OverpassError):
        raise ToolError(E_SOURCE) from None
    url = f"{SITE}/#map={zoom}/{p.lat:.5f}/{p.lon:.5f}"
    return {"tipo": p.tipo, "scope": {"lat": p.lat, "lon": p.lon, "raggio_m": p.raggio_m},
            "conteggi": counts, "totale": total, **extra, **source_fields(LABEL, url, None)}


def register_tools(registry: ToolRegistry, stack: AsyncExitStack) -> None:
    add_source_tool(
        registry,
        name="osm",
        intro="OpenStreetMap: cerca luoghi per nome, legge un elemento e profila un'area (commercio, turismo, "
              "trasporti).",
        operations=[
            Operation("cerca", "Cerca luoghi per nome o indirizzo (Nominatim).", Cerca, _cerca),
            Operation("dettaglio", "Elemento OpenStreetMap con la sua geometria (nodo, via o relazione).",
                      Dettaglio, _dettaglio),
            Operation("profilo", "Conteggi di punti d'interesse attorno a un punto: commerciale, turistico, "
                                 "trasporti.", Profilo, _profilo),
        ],
        libraries=["opendata-osm"],
        accepts_urls=False,
        temi=["territorio"],
    )
