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


def _ring(n, lon0=16.0, lat0=41.0, r=0.5):
    """Un anello chiuso di n vertici (n-1 distinti) su un cerchio: tanti vertici, forma semplice."""
    import math
    pts = [{"lat": lat0 + r * math.sin(2 * math.pi * i / (n - 1)), "lon": lon0 + r * math.cos(2 * math.pi * i / (n - 1))}
           for i in range(n - 1)]
    return pts + [pts[0]]


def _way(n, **tags):
    return [{"type": "way", "id": 5, "tags": {"name": "Zona", "landuse": "industrial", "note": "x" * 50, **tags},
             "geometry": _ring(n)}]


def _fake_overpass(elements, seen=None):
    async def overpass(query, **kwargs):
        if seen is not None:
            seen.update(query=query, **kwargs)
        return elements

    return overpass


async def test_osm_dettaglio_is_a_summary_by_default(monkeypatch, registry):
    seen = {}
    monkeypatch.setattr(zones, "_overpass", _fake_overpass(_way(500), seen))
    result = await call(registry, operazione="dettaglio", osm_type="way", osm_id=5)
    assert not result.is_error, text(result)
    assert seen["query"].endswith("way(5);out geom;") and seen["max_bytes"] == mcp_tools.MAX_OVERPASS_BYTES
    data = result.structured_content
    assert "feature" not in data and "geometria" not in data
    assert data["nome"] == "Zona" and data["osm_type"] == "way" and data["osm_id"] == 5
    assert data["tipo_geometria"] == "Polygon" and data["vertici"] == 500
    assert data["tag"] == {"name": "Zona", "landuse": "industrial"}  # solo i tag d'interesse
    south, west, north, east = data["bbox"]
    assert 40.49 < south < 40.51 and 41.49 < north < 41.51 and 15.49 < west < 15.51 and 16.49 < east < 16.51
    assert abs(data["centroide"]["lat"] - 41.0) < 0.01 and abs(data["centroide"]["lon"] - 16.0) < 0.01
    assert data["area_m2"] > 1e9
    assert data["source_label"] == "OpenStreetMap (ODbL)"
    assert data["source_url"] == "https://www.openstreetmap.org/way/5" and data["measured_at"] is None


async def test_osm_dettaglio_point_has_no_area(monkeypatch, registry):
    node = [{"type": "node", "id": 9, "lat": 41.1, "lon": 16.8, "tags": {"name": "Pino", "place": "quarter"}}]
    monkeypatch.setattr(zones, "_overpass", _fake_overpass(node))
    data = (await call(registry, operazione="dettaglio", osm_type="node", osm_id=9)).structured_content
    assert data["tipo_geometria"] == "Point" and data["vertici"] == 1 and data["area_m2"] is None
    assert data["centroide"] == {"lat": 41.1, "lon": 16.8}


async def test_osm_dettaglio_huge_polygon_geometry_is_simplified(monkeypatch, registry):
    monkeypatch.setattr(zones, "_overpass", _fake_overpass(_way(150_000)))
    result = await call(registry, operazione="dettaglio", osm_type="way", osm_id=5, geometria=True)
    assert not result.is_error, text(result)
    data = result.structured_content
    assert data["vertici"] == 150_000 and data["semplificata"] is True
    geom = data["geometria"]
    ring = geom["coordinates"][0]
    assert geom["type"] == "Polygon" and 4 <= len(ring) <= 2000 and ring[0] == ring[-1]
    assert data["vertici_geometria"] == len(ring)
    assert len(text(result)) < 200_000


async def test_osm_dettaglio_huge_multipolygon_is_capped_in_total(monkeypatch, registry):
    members = [{"type": "way", "role": "outer", "geometry": _ring(60_000, lon0=16.0 + 2 * i, lat0=41.0)}
               for i in range(3)]
    rel = [{"type": "relation", "id": 7, "tags": {"name": "Grande", "boundary": "administrative"},
            "members": members}]
    monkeypatch.setattr(zones, "_overpass", _fake_overpass(rel))
    data = (await call(registry, operazione="dettaglio", osm_type="relation", osm_id=7,
                       geometria=True)).structured_content
    assert data["tipo_geometria"] == "MultiPolygon" and data["vertici"] == 180_000
    total = sum(len(r) for poly in data["geometria"]["coordinates"] for r in poly)
    assert total <= 2000 and data["vertici_geometria"] == total and data["semplificata"] is True


async def test_osm_dettaglio_small_geometry_is_not_marked_simplified(monkeypatch, registry):
    monkeypatch.setattr(zones, "_overpass", _fake_overpass(_way(50)))
    data = (await call(registry, operazione="dettaglio", osm_type="way", osm_id=5,
                       geometria=True)).structured_content
    assert data["semplificata"] is False and len(data["geometria"]["coordinates"][0]) == 50


async def test_osm_dettaglio_response_too_large_is_an_italian_error(monkeypatch, registry, httpx_mock):
    monkeypatch.setattr(mcp_tools, "MAX_OVERPASS_BYTES", 1000)
    httpx_mock.add_response(url=osm_client.overpass_endpoints()[0],
                            json={"elements": [{"type": "node", "id": 1, "tags": {"name": "x" * 5000}}]})
    result = await call(registry, operazione="dettaglio", osm_type="node", osm_id=1)
    assert result.is_error and text(result) == (
        "L'elemento OpenStreetMap è troppo grande per essere letto: scegline uno più piccolo.")


async def test_overpass_post_stops_reading_at_the_cap(httpx_mock):
    httpx_mock.add_response(url=osm_client.overpass_endpoints()[0], content=b'{"elements": [' + b"1," * 5000 + b"1]}")
    with pytest.raises(osm_client.OverpassTooLarge):
        await osm_client.overpass_post("[out:json];node(1);out;", max_bytes=1000)


async def test_overpass_post_without_cap_still_parses(httpx_mock):
    httpx_mock.add_response(url=osm_client.overpass_endpoints()[0], json={"elements": [{"id": 1}]})
    assert await osm_client.overpass_post("[out:json];node(1);out;") == [{"id": 1}]


async def test_osm_dettaglio_not_found(monkeypatch, registry):
    async def get_zone(osm_type, osm_id, **kwargs):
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


def test_dettaglio_says_the_geometry_is_for_display(registry):
    (tool,) = registry.list_tools()
    field = tool.input_schema["properties"]["geometria"]["description"]
    assert "non per calcoli" in field and "topologia" in field and "scartano" in field
    assert "semplificata" in tool.description
    assert "non conserva la topologia" in mcp_tools._simplified.__doc__


async def test_overpass_post_does_not_rotate_on_a_non_retryable_4xx(httpx_mock):
    import httpx

    endpoints = osm_client.overpass_endpoints()
    assert len(endpoints) >= 2
    httpx_mock.add_response(url=endpoints[0], status_code=400, text="query errata")
    with pytest.raises(httpx.HTTPStatusError):
        await osm_client.overpass_post("[out:json];bad;", backoff_base=0.01)
    assert len(httpx_mock.get_requests()) == 1  # nessun altro mirror interpellato


async def test_overpass_post_still_rotates_on_a_retryable_status(httpx_mock):
    endpoints = osm_client.overpass_endpoints()
    httpx_mock.add_response(url=endpoints[0], status_code=504)
    httpx_mock.add_response(url=endpoints[1], json={"elements": [{"id": 2}]})
    assert await osm_client.overpass_post("[out:json];node(2);out;", backoff_base=0.01) == [{"id": 2}]
