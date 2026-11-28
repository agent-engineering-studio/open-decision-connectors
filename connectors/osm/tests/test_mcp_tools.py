"""Lo strumento ``osm``: Nominatim e Overpass sono sostituiti, niente rete."""

from __future__ import annotations

from contextlib import AsyncExitStack

import httpx
import pytest
from od_connectors_toolkit import ToolRegistry

from opendata_osm import client as osm_client
from opendata_osm import mcp_tools, zones

NOMINATIM = [
    {"display_name": "Bari, Puglia, Italia", "lat": "41.1171", "lon": "16.8719", "type": "administrative",
     "class": "boundary", "importance": 0.7, "boundingbox": ["41.0", "41.2", "16.7", "17.0"],
     "address": {"city": "Bari"}, "osm_type": "relation", "osm_id": 40289},
    {"display_name": "Bari, Sardegna", "lat": "39.9", "lon": "9.6", "type": "village", "class": "place",
     "importance": 0.3, "osm_type": "node", "osm_id": 11},
]


@pytest.fixture
def registry():
    reg = ToolRegistry()
    mcp_tools.register_tools(reg, AsyncExitStack())
    return reg


async def call(registry, **arguments):
    return await registry.call_tool("osm", arguments)


def text(result) -> str:
    return result.content[0].text


def test_registration_metadata(registry):
    (tool,) = registry.list_tools()
    assert tool.name == "osm"
    assert tool.meta == {"source": "osm", "libraries": ["opendata-osm"], "accepts_urls": False,
                         "temi": ["territorio"]}
    assert tool.input_schema["properties"]["operazione"]["enum"] == ["cerca", "dettaglio", "profilo"]
    assert tool.input_schema["properties"]["tipo"]["enum"] == ["commerciale", "turistico", "trasporti"]
    assert tool.input_schema["properties"]["osm_type"]["enum"] == ["node", "way", "relation"]


async def test_osm_cerca(monkeypatch, registry):
    seen = {}

    async def geocode(query, limit=5):
        seen.update(query=query, limit=limit)
        return NOMINATIM

    monkeypatch.setattr(osm_client, "geocode", geocode)
    result = await call(registry, operazione="cerca", testo="Bari", limit=2)
    assert not result.is_error, text(result)
    assert seen == {"query": "Bari", "limit": 2}
    data = result.structured_content
    assert data["conteggio"] == 2
    assert data["risultati"][0] == {
        "nome": "Bari, Puglia, Italia", "lat": 41.1171, "lon": 16.8719, "tipo": "administrative",
        "classe": "boundary", "importanza": 0.7, "bbox": ["41.0", "41.2", "16.7", "17.0"],
        "indirizzo": {"city": "Bari"}, "osm_type": "relation", "osm_id": 40289,
        "url": "https://www.openstreetmap.org/relation/40289"}
    assert data["source_label"] == "OpenStreetMap (ODbL)"
    assert data["source_url"] == "https://www.openstreetmap.org/relation/40289"
    assert data["measured_at"] is None


async def test_osm_cerca_without_results(monkeypatch, registry):
    async def geocode(query, limit=5):
        return []

    monkeypatch.setattr(osm_client, "geocode", geocode)
    result = await call(registry, operazione="cerca", testo="xyzzy")
    data = result.structured_content
    assert data["risultati"] == [] and data["source_url"] == "https://www.openstreetmap.org/"


async def test_osm_dettaglio(monkeypatch, registry):
    seen = {}
    feature = {"type": "Feature", "properties": {"name": "Zona", "osm_type": "way", "osm_id": 5},
               "geometry": {"type": "Point", "coordinates": [16.8, 41.1]}}

    async def get_zone(osm_type, osm_id):
        seen.update(osm_type=osm_type, osm_id=osm_id)
        return feature

    monkeypatch.setattr(zones, "get_zone", get_zone)
    result = await call(registry, operazione="dettaglio", osm_type="way", osm_id=5)
    assert not result.is_error, text(result)
    assert seen == {"osm_type": "way", "osm_id": 5}
    data = result.structured_content
    assert data["feature"] == feature and data["nome"] == "Zona"
    assert data["source_label"] == "OpenStreetMap (ODbL)"
    assert data["source_url"] == "https://www.openstreetmap.org/way/5" and data["measured_at"] is None


async def test_osm_dettaglio_not_found(monkeypatch, registry):
    async def get_zone(osm_type, osm_id):
        return None

    monkeypatch.setattr(zones, "get_zone", get_zone)
    result = await call(registry, operazione="dettaglio", osm_type="node", osm_id=9)
    assert result.is_error and text(result) == "Elemento OpenStreetMap non trovato: node/9."


@pytest.mark.parametrize("tipo, funzione", [
    ("commerciale", "overpass_commercial_counts"),
    ("turistico", "overpass_tourism_counts"),
    ("trasporti", "overpass_transport_counts"),
])
async def test_osm_profilo_dispatches(monkeypatch, registry, tipo, funzione):
    calls = []

    def counts_for(name):
        async def counts(**kwargs):
            calls.append((name, kwargs))
            return {"a": 3, "stazioni_treno": 1, "ricettivita": 2, "totale": 6}
        return counts

    async def landmarks(*, bbox, limit=25, timeout=30.0):
        calls.append(("landmarks", {"bbox": bbox, "limit": limit}))
        return [{"name": "Castello", "kind": "castle"}]

    for name in ("overpass_commercial_counts", "overpass_tourism_counts", "overpass_transport_counts"):
        monkeypatch.setattr(osm_client, name, counts_for(name))
    monkeypatch.setattr(osm_client, "overpass_tourism_landmarks", landmarks)

    result = await call(registry, operazione="profilo", tipo=tipo, lat=41.1, lon=16.8, raggio_m=2000)
    assert not result.is_error, text(result)
    assert [c[0] for c in calls if c[0] != "landmarks"] == [funzione]
    assert calls[0] == (funzione, {"around": (41.1, 16.8, 2000)})
    data = result.structured_content
    assert data["tipo"] == tipo and data["totale"] == 6 and "totale" not in data["conteggi"]
    assert data["scope"] == {"lat": 41.1, "lon": 16.8, "raggio_m": 2000}
    assert data["source_label"] == "OpenStreetMap (ODbL)" and data["measured_at"] is None
    assert data["source_url"].startswith("https://www.openstreetmap.org/#map=")
    if tipo == "turistico":
        assert data["poli"] == [{"name": "Castello", "kind": "castle"}]
        assert data["totale_ricettivita"] == 2 and data["totale_culturale"] == 4
        assert [c[0] for c in calls] == [funzione, "landmarks"]
    elif tipo == "trasporti":
        assert data["ha_stazione_treno"] is True and len(calls) == 1
    else:
        assert len(calls) == 1


async def test_osm_profilo_default_radius(monkeypatch, registry):
    seen = {}

    async def counts(**kwargs):
        seen.update(kwargs)
        return {"totale": 0}

    monkeypatch.setattr(osm_client, "overpass_commercial_counts", counts)
    result = await call(registry, operazione="profilo", tipo="commerciale", lat=41.1, lon=16.8)
    assert not result.is_error, text(result)
    assert seen == {"around": (41.1, 16.8, 1500)}


@pytest.mark.parametrize("arguments, field", [
    ({"operazione": "cerca", "testo": ""}, "testo"),
    ({"operazione": "cerca", "testo": "Bari", "limit": 11}, "limit"),
    ({"operazione": "dettaglio", "osm_type": "area", "osm_id": 1}, "osm_type"),
    ({"operazione": "dettaglio", "osm_type": "way", "osm_id": 0}, "osm_id"),
    ({"operazione": "dettaglio", "osm_type": "way", "osm_id": "1;out"}, "osm_id"),
    ({"operazione": "profilo", "tipo": "commerciale", "lat": 91, "lon": 0}, "lat"),
    ({"operazione": "profilo", "tipo": "commerciale", "lat": 0, "lon": 181}, "lon"),
    ({"operazione": "profilo", "tipo": "commerciale", "lat": 0, "lon": 0, "raggio_m": 99}, "raggio_m"),
    ({"operazione": "profilo", "tipo": "commerciale", "lat": 0, "lon": 0, "raggio_m": 5001}, "raggio_m"),
    ({"operazione": "profilo", "tipo": "sanitario", "lat": 0, "lon": 0}, "tipo"),
    ({"operazione": "profilo", "tipo": "commerciale", "lat": float("nan"), "lon": 0}, "lat"),
])
async def test_osm_rejects_bad_parameters(registry, arguments, field):
    result = await call(registry, **arguments)
    assert result.is_error and f"«{field}»" in text(result)


@pytest.mark.parametrize("error", [httpx.ReadTimeout("secret"), osm_client.OverpassError("secret")])
async def test_osm_source_failure_is_fixed(monkeypatch, registry, error):
    async def counts(**kwargs):
        raise error

    monkeypatch.setattr(osm_client, "overpass_transport_counts", counts)
    result = await call(registry, operazione="profilo", tipo="trasporti", lat=41.1, lon=16.8)
    assert result.is_error and text(result) == "OpenStreetMap non ha risposto in modo utilizzabile."
