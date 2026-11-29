"""Lo strumento ``pug``: portale CKAN e risorsa sono simulati, niente rete."""

from __future__ import annotations

from contextlib import AsyncExitStack
from urllib.parse import parse_qs

import json

import httpcore
import httpx
import pytest
from od_connectors_toolkit import ToolRegistry, safe_client

import opendata_pug
from opendata_pug import PugZoning, mcp_tools

SQUARE = [[16.8, 40.7], [17.0, 40.7], [17.0, 40.9], [16.8, 40.9], [16.8, 40.7]]
FEATURES = [
    {"type": "Feature", "properties": {"zona": "D"}, "geometry": {"type": "Polygon", "coordinates": [SQUARE]}},
    {"type": "Feature", "properties": {"zona": "B"}, "geometry": {"type": "Polygon", "coordinates": [
        [[17.1, 40.7], [17.2, 40.7], [17.2, 40.9], [17.1, 40.9], [17.1, 40.7]]]}},
]
ZONING = PugZoning(zone_key="zona", features=FEATURES, dataset_title="Zonizzazione PUG Gioia del Colle",
                   source_url="https://dati.puglia.it/dataset/pug/zoning.geojson", licenza="IODL 2.0")
PACKAGE = {
    "title": "Zonizzazione PUG Gioia del Colle", "notes": "zone omogenee",
    "organization": {"title": "Comune di Gioia del Colle"}, "license_title": "IODL 2.0",
    "resources": [{"format": "GeoJSON", "url": "https://dati.puglia.it/dataset/pug/zoning.geojson"}],
}
GEOJSON = {"type": "FeatureCollection", "features": FEATURES}


@pytest.fixture
def registry():
    reg = ToolRegistry()
    mcp_tools.register_tools(reg, AsyncExitStack())
    return reg


async def call(registry, **arguments):
    return await registry.call_tool("pug", arguments)


def text(result) -> str:
    return result.content[0].text


def _fake_zoning(monkeypatch, zoning, seen=None):
    async def fetch_zoning(*, comune_nome, base_url, client=None, max_bytes=None):
        if seen is not None:
            seen.update(comune_nome=comune_nome, base_url=base_url, client=client)
        return zoning

    monkeypatch.setattr(opendata_pug, "fetch_zoning", fetch_zoning)


def test_registration_metadata(registry):
    (tool,) = registry.list_tools()
    assert tool.name == "pug"
    assert tool.meta == {"source": "pug", "libraries": ["opendata-pug", "opendata-ckan", "opendata-osm"],
                         "accepts_urls": False, "temi": ["territorio"]}
    assert tool.input_schema["properties"]["operazione"]["enum"] == ["zonizzazione", "zona_punto"]
    assert not [p for p in tool.input_schema["properties"] if p.endswith("url") or p == "portale"]


async def test_zonizzazione(monkeypatch, registry):
    seen = {}
    _fake_zoning(monkeypatch, ZONING, seen)
    result = await call(registry, operazione="zonizzazione", comune="Gioia del Colle")
    assert not result.is_error, text(result)
    assert seen["comune_nome"] == "Gioia del Colle" and seen["base_url"] == "https://dati.puglia.it"
    data = result.structured_content
    assert data["trovato"] is True and data["numero_zone"] == 2 and data["zone_key"] == "zona"
    assert "features" not in data  # senza geometrie
    assert data["source_label"] == "dati.puglia.it"
    assert data["source_url"] == "https://dati.puglia.it/dataset/pug/zoning.geojson"
    assert data["measured_at"] is None


async def test_pug_has_no_geometries(monkeypatch, registry):
    _fake_zoning(monkeypatch, ZONING)
    result = await call(registry, operazione="zonizzazione", comune="Gioia del Colle")
    assert "features" not in result.structured_content and "coordinates" not in text(result)
    assert result.structured_content["numero_zone"] == len(ZONING.features)


async def test_pug_not_found(monkeypatch, registry):
    _fake_zoning(monkeypatch, None)
    for operazione, extra in (("zonizzazione", {}), ("zona_punto", {"lat": 40.8, "lon": 16.9})):
        result = await call(registry, operazione=operazione, comune="Atlantide", **extra)
        assert not result.is_error
        assert result.structured_content["trovato"] is False
        assert result.structured_content["source_label"] == "dati.puglia.it"
        assert result.structured_content["source_url"] == "https://dati.puglia.it"


async def test_zona_punto(monkeypatch, registry):
    _fake_zoning(monkeypatch, ZONING)
    inside = (await call(registry, operazione="zona_punto", comune="Gioia del Colle", lat=40.8, lon=16.9))
    assert inside.structured_content["trovato"] is True and inside.structured_content["zona"] == "D"
    assert inside.structured_content["zone_key"] == "zona" and "features" not in inside.structured_content
    outside = (await call(registry, operazione="zona_punto", comune="Gioia del Colle", lat=41.5, lon=12.0))
    assert outside.structured_content["trovato"] is True and outside.structured_content["zona"] is None


@pytest.mark.parametrize("lat, lon", [(91, 10), (-91, 10), (41, 181), (41, -181)])
async def test_coordinates_are_checked(monkeypatch, registry, lat, lon):
    async def fetch_zoning(**kwargs):  # pragma: no cover
        raise AssertionError("la fonte non va chiamata")

    monkeypatch.setattr(opendata_pug, "fetch_zoning", fetch_zoning)
    result = await call(registry, operazione="zona_punto", comune="Bari", lat=lat, lon=lon)
    assert result.is_error and text(result).startswith("Parametri non validi per l'operazione «zona_punto»: ")


@pytest.mark.parametrize("comune", ["", " ", "x" * 501, 5, None])
async def test_comune_is_checked(registry, comune):
    result = await call(registry, operazione="zonizzazione", comune=comune)
    assert result.is_error


async def test_the_ckan_client_is_capped_and_goes_through_safe_client(monkeypatch, registry):
    made = []

    def fake(**kwargs):
        made.append(kwargs)
        return httpx.AsyncClient()

    monkeypatch.setattr(mcp_tools, "safe_client", fake)
    seen = {}
    _fake_zoning(monkeypatch, None, seen)
    await call(registry, operazione="zonizzazione", comune="Bari")
    assert len(made) == 1
    assert type(seen["client"]).__name__ == "CkanClient"
    assert type(seen["client"]._provided).__name__ == "_Watched"
    assert type(seen["client"]._provided._capped).__name__ == "CappedClient"


# --- ricerca e scarico simulati: dove va a finire ciò che scrive chi chiama --------------------------------


@pytest.fixture
def via_httpx_mock(monkeypatch):
    monkeypatch.setattr(mcp_tools, "safe_client", lambda **kw: httpx.AsyncClient(follow_redirects=True))


async def test_end_to_end_with_mocked_portal(httpx_mock, via_httpx_mock, registry):
    httpx_mock.add_response(json={"success": True, "result": {"results": [PACKAGE]}})
    httpx_mock.add_response(url="https://dati.puglia.it/dataset/pug/zoning.geojson", json=GEOJSON)
    result = await call(registry, operazione="zona_punto", comune="Gioia del Colle", lat=40.8, lon=16.9)
    assert not result.is_error, text(result)
    assert result.structured_content["zona"] == "D" and result.structured_content["licenza"] == "IODL 2.0"
    search = httpx_mock.get_requests()[0]
    assert search.url.host == "dati.puglia.it" and search.url.path == "/api/3/action/package_search"


def _big_geojson(target_bytes: int) -> dict:
    ring = [[16.0 + i * 1e-5, 40.0 + i * 1e-5] for i in range(60)] + [[16.0, 40.0]]
    feature = {"type": "Feature", "properties": {"zona": "D"}, "geometry": {"type": "Polygon", "coordinates": [ring]}}
    count = target_bytes // len(json.dumps(feature)) + 1
    return {"type": "FeatureCollection", "features": [feature] * count}


async def test_a_real_sized_geojson_is_read_and_only_a_summary_comes_back(httpx_mock, via_httpx_mock, registry):
    geojson = _big_geojson(1_100_000)
    assert len(json.dumps(geojson)) > 1_000_000  # oltre i 512 KB del client CKAN
    httpx_mock.add_response(json={"success": True, "result": {"results": [PACKAGE]}})
    httpx_mock.add_response(url="https://dati.puglia.it/dataset/pug/zoning.geojson", json=geojson)
    result = await call(registry, operazione="zonizzazione", comune="Gioia del Colle")
    assert not result.is_error, text(result)
    data = result.structured_content
    assert data["trovato"] is True and data["numero_zone"] == len(geojson["features"])
    assert "features" not in data and "coordinates" not in text(result) and len(text(result)) < 2000


async def test_a_geojson_over_the_cap_is_found_but_too_large(monkeypatch, httpx_mock, via_httpx_mock, registry):
    monkeypatch.setattr(mcp_tools, "MAX_GEOJSON_BYTES", 100_000)
    httpx_mock.add_response(json={"success": True, "result": {"results": [PACKAGE]}})
    httpx_mock.add_response(url="https://dati.puglia.it/dataset/pug/zoning.geojson", json=_big_geojson(300_000))
    for operazione, extra in (("zonizzazione", {}), ("zona_punto", {"lat": 40.0, "lon": 16.0})):
        if extra:
            httpx_mock.add_response(json={"success": True, "result": {"results": [PACKAGE]}})
            httpx_mock.add_response(url="https://dati.puglia.it/dataset/pug/zoning.geojson",
                                    json=_big_geojson(300_000))
        result = await call(registry, operazione=operazione, comune="Gioia del Colle", **extra)
        assert not result.is_error, text(result)
        assert result.structured_content["trovato"] is False
        assert result.structured_content["motivo"] == "dataset trovato ma troppo grande per essere letto"


async def test_not_found_has_no_reason(monkeypatch, registry):
    _fake_zoning(monkeypatch, None)
    result = await call(registry, operazione="zonizzazione", comune="Atlantide")
    assert "motivo" not in result.structured_content


async def test_the_comune_only_reaches_the_query_parameter(httpx_mock, via_httpx_mock, registry):
    httpx_mock.add_response(json={"success": True, "result": {"results": []}})
    hostile = "Bari&base_url=http://evil.example/&x=../../../etc/passwd#frag"
    result = await call(registry, operazione="zonizzazione", comune=hostile)
    assert result.structured_content["trovato"] is False
    (request,) = httpx_mock.get_requests()
    assert request.url.host == "dati.puglia.it" and request.url.path == "/api/3/action/package_search"
    query = parse_qs(request.url.query.decode())
    assert set(query) == {"q", "rows"} and hostile in query["q"][0]


# --- il vero safe_client: la risorsa la indica il portale, non è affidabile --------------------------------


class _Stream(httpcore.AsyncNetworkStream):
    def __init__(self, reply: bytes) -> None:
        self._reply = reply

    async def read(self, max_bytes, timeout=None):
        data, self._reply = self._reply[:max_bytes], self._reply[max_bytes:]
        return data

    async def write(self, buffer, timeout=None):
        return None

    async def aclose(self):
        return None

    async def start_tls(self, ssl_context, server_hostname=None, timeout=None):
        return self

    def get_extra_info(self, info):
        return None


class _Network(httpcore.AsyncNetworkBackend):
    def __init__(self, replies: list[bytes]) -> None:
        self.replies, self.connected = list(replies), []

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        self.connected.append(host)
        return _Stream(self.replies.pop(0))

    async def connect_unix_socket(self, path, timeout=None, socket_options=None):  # pragma: no cover
        raise AssertionError

    async def sleep(self, seconds):  # pragma: no cover
        return None


def _ok(body: bytes) -> bytes:
    return (b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\nContent-Length: "
            + str(len(body)).encode() + b"\r\n\r\n" + body)


def _search(resource_url: str) -> bytes:
    import json

    package = {**PACKAGE, "resources": [{"format": "GeoJSON", "url": resource_url}]}
    return _ok(json.dumps({"success": True, "result": {"results": [package]}}).encode())


@pytest.fixture
def real_client(monkeypatch):
    def install(*replies: bytes):
        async def resolver(host, port):
            return {"interno.esempio.it": ["10.0.0.5"]}.get(host, ["93.184.216.34"])

        network = _Network(list(replies))
        monkeypatch.setattr(mcp_tools, "safe_client", lambda **kw: safe_client(_backend=network, _resolver=resolver, **kw))
        return network

    return install


@pytest.mark.parametrize("resource", ["http://interno.esempio.it/z.geojson", "http://127.0.0.1/z.geojson",
                                      "http://169.254.169.254/latest/meta-data"])
async def test_a_resource_pointing_to_an_internal_address_is_never_fetched(real_client, registry, resource):
    network = real_client(_search(resource))
    result = await call(registry, operazione="zonizzazione", comune="Gioia del Colle")
    assert not result.is_error and result.structured_content["trovato"] is False
    assert network.connected == ["93.184.216.34"]  # solo il portale: la risorsa interna non ha ricevuto nulla


async def test_the_real_path_reads_the_resource(real_client, registry):
    import json

    network = real_client(_search("https://dati.puglia.it/dataset/pug/zoning.geojson"),
                          _ok(json.dumps(GEOJSON).encode()))
    result = await call(registry, operazione="zonizzazione", comune="Gioia del Colle")
    assert not result.is_error, text(result)
    assert result.structured_content["trovato"] is True and result.structured_content["numero_zone"] == 2
    assert len(network.connected) == 2


async def test_a_huge_resource_is_stopped_by_the_body_cap(monkeypatch, real_client, registry):
    from od_connectors_toolkit import net

    monkeypatch.setattr(net, "MAX_BODY_BYTES", 2000)
    real_client(_search("https://dati.puglia.it/z.geojson"), _ok(b"x" * 50_000))
    result = await call(registry, operazione="zonizzazione", comune="Gioia del Colle")
    assert result.structured_content["trovato"] is False  # la libreria è fail-safe: «non interpretabile»
