"""Lo strumento MCP ``osm``: ricerca di luoghi, elementi OpenStreetMap e profili di un'area.

Gli indirizzi di Nominatim e Overpass sono fissi (li sceglie l'operatore con ``NOMINATIM_URL`` e
``OVERPASS_URL``): chi chiama passa solo testo e coordinate, mai indirizzi.
"""

from __future__ import annotations

from contextlib import AsyncExitStack
from typing import Annotated, Any, Literal

import heapq
import math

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
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StrictBool

from opendata_osm import client as osm_client
from opendata_osm import zones
from opendata_osm.geojson import feature_area_m2

__all__ = ["register_tools"]

LABEL = "OpenStreetMap (ODbL)"
SITE = "https://www.openstreetmap.org"
E_SOURCE = "OpenStreetMap non ha risposto in modo utilizzabile."
LANDMARKS = 25
RAGGIO_DEFAULT = 1500
MAX_OVERPASS_BYTES = 5 * 1024 * 1024  # tetto sulla risposta di Overpass, byte già decodificati
MAX_VERTICES = 2000  # tetto ai vertici della geometria restituita (con ``geometria``)
MIN_RING = 4  # un anello chiuso valido ha almeno 4 punti (il primo ripetuto in fondo)
_PRESORT = 20_000  # oltre questo numero un anello si dirada prima della semplificazione
E_TOO_LARGE = "L'elemento OpenStreetMap è troppo grande per essere letto: scegline uno più piccolo."
TAGS_OF_INTEREST = ("name", "official_name", "ref:ISTAT", "admin_level", "boundary", "place", "landuse",
                    "leisure", "population", "wikidata", "website")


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
    geometria: StrictBool = Field(
        False, description="Se vero, aggiunge la geometria semplificata (al massimo 2000 vertici), buona per "
                           "mostrarla, non per calcoli di intersezione o di area (usa «area_m2»): la "
                           "semplificazione non conserva la topologia e oltre 500 anelli i più corti si "
                           "scartano; «semplificata» dice se è accaduto. Altrimenti solo un riassunto.")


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


def _rings(geom: dict[str, Any]) -> list[list[list[float]]]:
    """Tutti gli anelli di una geometria, i contorni esterni prima, ciascun gruppo dal più lungo."""
    kind, coords = geom.get("type"), geom.get("coordinates") or []
    polygons = [coords] if kind == "Polygon" else coords if kind == "MultiPolygon" else []
    outers = [poly[0] for poly in polygons if poly]
    inners = [r for poly in polygons for r in poly[1:]]
    return sorted(outers, key=len, reverse=True) + sorted(inners, key=len, reverse=True)


def _perpendicular(p: list[float], a: list[float], b: list[float]) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    if dx == 0 and dy == 0:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    return abs(dy * (p[0] - a[0]) - dx * (p[1] - a[1])) / math.hypot(dx, dy)


def _reduce(ring: list[list[float]], keep: int) -> list[list[float]]:
    """Riduce un anello chiuso a ``keep`` punti al più: Douglas-Peucker, prima i punti più importanti."""
    if len(ring) <= keep:
        return ring
    if len(ring) > _PRESORT:
        step = math.ceil(len(ring) / _PRESORT)
        ring = ring[::step] + ([ring[-1]] if (len(ring) - 1) % step else [])
    if len(ring) <= keep:
        return ring
    # Per ogni tratto si cerca il punto più lontano; si tiene quello col distacco maggiore, a turno.
    last = len(ring) - 1
    kept = {0, last}
    heap: list[tuple[float, int, int, int]] = []

    def push(lo: int, hi: int) -> None:
        if hi - lo < 2:
            return
        far = max(range(lo + 1, hi), key=lambda i: _perpendicular(ring[i], ring[lo], ring[hi]))
        heapq.heappush(heap, (-_perpendicular(ring[far], ring[lo], ring[hi]), far, lo, hi))

    push(0, last)
    while heap and len(kept) < keep:
        _, far, lo, hi = heapq.heappop(heap)
        kept.add(far)
        push(lo, far)
        push(far, hi)
    return [ring[i] for i in sorted(kept)]


def _simplified(geom: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """La geometria con al più ``MAX_VERTICES`` vertici in tutto (coordinate a 5 decimali) e il loro numero.

    Serve a MOSTRARE la forma, non a calcolare: Douglas-Peucker non conserva la topologia (in casi estremi il
    risultato può autointersecarsi) e l'arrotondamento a 5 decimali può ridurre un poligono minuscolo a un anello
    degenere; ogni anello tiene almeno 4 punti, quindi oltre ``MAX_VERTICES // 4`` anelli i più corti vengono
    scartati. ``semplificata`` nel risultato dice che qualcosa è stato tolto.
    """
    kind = geom.get("type")
    if kind == "Point":
        lon, lat = geom["coordinates"][:2]
        return {"type": "Point", "coordinates": [round(lon, 5), round(lat, 5)]}, 1
    rings = _rings(geom)[: MAX_VERTICES // MIN_RING]
    total = sum(len(r) for r in rings) or 1
    allowed = {id(r): max(MIN_RING, MAX_VERTICES * len(r) // total) for r in rings}
    while sum(min(len(r), allowed[id(r)]) for r in rings) > MAX_VERTICES:  # i minimi hanno sforato
        biggest = max(rings, key=lambda r: allowed[id(r)])
        allowed[id(biggest)] = max(MIN_RING, allowed[id(biggest)] - 1)
    kept = {id(r): [[round(x, 5), round(y, 5)] for x, y in _reduce(r, allowed[id(r)])] for r in rings}
    coords = geom.get("coordinates") or []
    polygons = [coords] if kind == "Polygon" else coords
    out = []
    for poly in polygons:
        parts = [kept[id(r)] for r in poly if id(r) in kept]
        if parts and id(poly[0]) in kept:
            out.append(parts)
    count = sum(len(r) for poly in out for r in poly)
    if kind == "Polygon" and out:
        return {"type": "Polygon", "coordinates": out[0]}, count
    return {"type": "MultiPolygon", "coordinates": out}, count


def _summary(feature: dict[str, Any]) -> dict[str, Any]:
    geom = feature.get("geometry") or {}
    props = feature.get("properties") or {}
    if geom.get("type") == "Point":
        outer = [geom["coordinates"]]
        vertices = 1
    else:
        vertices = sum(len(ring) for ring in _rings(geom))
        polygons = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
        outer = [pt for poly in polygons if poly for pt in poly[0]]
    lons, lats = [pt[0] for pt in outer], [pt[1] for pt in outer]
    bbox = [min(lats), min(lons), max(lats), max(lons)] if outer else None
    centroid = {"lat": (bbox[0] + bbox[2]) / 2, "lon": (bbox[1] + bbox[3]) / 2} if bbox else None
    area = round(feature_area_m2(feature)) if geom.get("type") in ("Polygon", "MultiPolygon") else None
    return {"nome": props.get("name"), "osm_type": props.get("osm_type"), "osm_id": props.get("osm_id"),
            "tag": {k: props[k] for k in TAGS_OF_INTEREST if k in props},
            "tipo_geometria": geom.get("type"), "vertici": vertices, "bbox": bbox, "centroide": centroid,
            "area_m2": area}


async def _dettaglio(params: BaseModel) -> dict[str, Any]:
    p: Dettaglio = params  # type: ignore[assignment]
    try:
        feature = await zones.get_zone(p.osm_type, p.osm_id, max_bytes=MAX_OVERPASS_BYTES)
    except osm_client.OverpassTooLarge:
        raise ToolError(E_TOO_LARGE) from None
    except (httpx.HTTPError, osm_client.OverpassError):
        raise ToolError(E_SOURCE) from None
    if feature is None:
        raise ToolError(f"Elemento OpenStreetMap non trovato: {p.osm_type}/{p.osm_id}.")
    out = _summary(feature)
    if p.geometria:
        geometry, count = _simplified(feature["geometry"])
        out |= {"geometria": geometry, "vertici_geometria": count, "semplificata": count < out["vertici"]}
    return {**out, **source_fields(LABEL, _element_url(p.osm_type, p.osm_id), None)}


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
            Operation("dettaglio", "Riassunto di un elemento (nodo, via o relazione); la geometria, solo se richiesta, è semplificata.",
                      Dettaglio, _dettaglio),
            Operation("profilo", "Conteggi di punti d'interesse attorno a un punto: commerciale, turistico, "
                                 "trasporti.", Profilo, _profilo),
        ],
        libraries=["opendata-osm"],
        accepts_urls=False,
        temi=["territorio"],
    )
