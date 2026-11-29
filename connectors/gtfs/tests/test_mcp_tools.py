"""Lo strumento ``gtfs``: solo risposte simulate, niente rete."""

from __future__ import annotations

import io
import zipfile
from contextlib import AsyncExitStack

import httpcore
import httpx
import pytest
from od_connectors_toolkit import ToolRegistry, safe_client

from opendata_gtfs import GtfsStop, mcp_tools

FEED = "https://dati.esempio.it/gtfs.zip"


def _zip(files: dict[str, bytes | str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _stops_zip(n: int) -> bytes:
    rows = "".join(f"S{i},Fermata {i},{40 + i / 100000},16.9\n" for i in range(n))
    return _zip({"stops.txt": "stop_id,stop_name,stop_lat,stop_lon\n" + rows})


@pytest.fixture
def calls(monkeypatch):
    """Le richieste passano da ``safe_client``: lo sostituisco con un client che pytest-httpx intercetta."""
    made: list[dict] = []

    def fake(**kwargs):
        made.append(kwargs)
        return httpx.AsyncClient(follow_redirects=True)

    monkeypatch.setattr(mcp_tools, "safe_client", fake)
    return made


@pytest.fixture
def registry():
    reg = ToolRegistry()
    mcp_tools.register_tools(reg, AsyncExitStack())
    return reg


async def call(registry, **arguments):
    return await registry.call_tool("gtfs", arguments)


def text(result) -> str:
    return result.content[0].text


def test_registration_metadata(registry):
    (tool,) = registry.list_tools()
    assert tool.name == "gtfs"
    assert tool.meta == {"source": "gtfs", "libraries": ["opendata-gtfs"], "accepts_urls": True,
                         "temi": ["mobilita"]}
    assert tool.input_schema["properties"]["operazione"]["enum"] == ["fermate"]
    assert "feed_url" in tool.input_schema["properties"]


async def test_fermate_downloads_through_safe_client(httpx_mock, calls, registry):
    httpx_mock.add_response(url=FEED, content=_stops_zip(3))
    result = await call(registry, operazione="fermate", feed_url=FEED)
    assert not result.is_error, text(result)
    assert len(calls) == 1
    data = result.structured_content
    assert data["totale"] == 3
    assert data["fermate"][0] == {"stop_id": "S0", "nome": "Fermata 0", "lat": 40.0, "lon": 16.9}
    assert data["source_label"] == "Feed GTFS (dati.esempio.it)"
    assert data["source_url"] == FEED and data["measured_at"] is None


async def test_gtfs_caps_stops(monkeypatch, registry):
    async def fetch(url, *, client=None):
        return [GtfsStop(f"S{i}", f"F{i}", 40.0, 16.0) for i in range(1500)]

    monkeypatch.setattr(mcp_tools, "fetch_stops", fetch)
    data = (await call(registry, operazione="fermate", feed_url=FEED, limit=10)).structured_content
    assert data["totale"] == 1500 and len(data["fermate"]) == 10


async def test_fetch_stops_gets_a_capped_client(monkeypatch, registry, calls):
    seen = {}

    async def fetch(url, *, client=None):
        seen.update(url=url, client=client)
        return []

    monkeypatch.setattr(mcp_tools, "fetch_stops", fetch)
    await call(registry, operazione="fermate", feed_url=FEED)
    assert seen["url"] == FEED and type(seen["client"]).__name__ == "CappedClient"
    assert seen["client"]._limit == mcp_tools.MAX_ZIP_BYTES


@pytest.mark.parametrize("feed", ["file:///etc/passwd", "ftp://e.it/f.zip", "/relativo.zip",
                                  "https://u:p@e.it/f.zip", "", "http://127.0.0.1/f.zip", "http://localhost/f.zip"])
async def test_gtfs_rejects_non_http_feed(monkeypatch, registry, feed):
    async def fetch(*a, **k):  # pragma: no cover
        raise AssertionError("fetch_stops non va chiamata")

    monkeypatch.setattr(mcp_tools, "fetch_stops", fetch)
    result = await call(registry, operazione="fermate", feed_url=feed)
    assert result.is_error
    assert text(result).startswith("Parametri non validi per l'operazione «fermate»: «feed_url» non è valido: ")
    assert "etc/passwd" not in text(result) and ":p@" not in text(result)


@pytest.mark.parametrize("limit", [0, 1001, True, "5"])
async def test_limit_is_checked(registry, limit):
    result = await call(registry, operazione="fermate", feed_url=FEED, limit=limit)
    assert result.is_error and "il limite va da 1 a 1000" in text(result)


async def test_zip_bomb_is_refused(httpx_mock, calls, registry):
    bomb = _zip({"stops.txt": b"stop_id,stop_name,stop_lat,stop_lon\n" + b"0" * (40 * 1024 * 1024)})
    httpx_mock.add_response(url=FEED, content=bomb)
    result = await call(registry, operazione="fermate", feed_url=FEED)
    assert result.is_error and text(result) == mcp_tools.E_FEED


async def test_zip_with_parent_directory_names_is_refused(httpx_mock, calls, registry):
    feed = _zip({"stops.txt": "stop_id,stop_name,stop_lat,stop_lon\nS,s,1,2\n", "../../etc/cron.d/x": b"x"})
    httpx_mock.add_response(url=FEED, content=feed)
    result = await call(registry, operazione="fermate", feed_url=FEED)
    assert result.is_error and text(result) == mcp_tools.E_FEED


async def test_oversized_entry_is_refused(monkeypatch, httpx_mock, calls, registry):
    monkeypatch.setattr("opendata_gtfs.parser.MAX_ENTRY_BYTES", 100)
    httpx_mock.add_response(url=FEED, content=_zip({"stops.txt": "stop_id,stop_name,stop_lat,stop_lon\n" + "S,s,1,2\n" * 50}))
    result = await call(registry, operazione="fermate", feed_url=FEED)
    assert result.is_error and text(result) == mcp_tools.E_FEED


async def test_not_a_zip_is_refused(httpx_mock, calls, registry):
    httpx_mock.add_response(url=FEED, content=b"<html>pagina</html>")
    result = await call(registry, operazione="fermate", feed_url=FEED)
    assert result.is_error and text(result) == mcp_tools.E_FEED


async def test_huge_download_is_stopped_by_the_cap(monkeypatch, httpx_mock, calls, registry):
    monkeypatch.setattr(mcp_tools, "MAX_ZIP_BYTES", 1000)
    httpx_mock.add_response(url=FEED, content=_stops_zip(500))
    result = await call(registry, operazione="fermate", feed_url=FEED)
    assert result.is_error and "troppo grande" in text(result)


async def test_source_error_is_italian_and_opaque(httpx_mock, calls, registry):
    httpx_mock.add_response(url=FEED, status_code=502, text="SEGRETO-INTERNO")
    result = await call(registry, operazione="fermate", feed_url=FEED)
    assert result.is_error and text(result) == mcp_tools.E_SOURCE


# --- il vero safe_client, con una rete finta ---------------------------------------------------------------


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
    """Una rete finta: ogni connessione che arriva fin qui riceve la stessa risposta e viene registrata."""

    def __init__(self, reply: bytes) -> None:
        self.reply, self.connected = reply, []

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        self.connected.append(host)
        return _Stream(self.reply)

    async def connect_unix_socket(self, path, timeout=None, socket_options=None):  # pragma: no cover
        raise AssertionError

    async def sleep(self, seconds):  # pragma: no cover
        return None


def _redirect(location: str) -> bytes:
    return (f"HTTP/1.1 302 Found\r\nLocation: {location}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n").encode()


def _ok(body: bytes) -> bytes:
    return (b"HTTP/1.1 200 OK\r\nContent-Type: application/zip\r\nConnection: close\r\nContent-Length: "
            + str(len(body)).encode() + b"\r\n\r\n" + body)


@pytest.fixture
def real_client(monkeypatch):
    """``safe_client`` vero (controllo degli indirizzi incluso); cambiano solo il DNS e la rete."""

    def install(reply: bytes):
        async def resolver(host, port):
            return {"interno.esempio.it": ["10.0.0.5"]}.get(host, ["93.184.216.34"])

        network = _Network(reply)
        monkeypatch.setattr(mcp_tools, "safe_client", lambda **kw: safe_client(_backend=network, _resolver=resolver, **kw))
        return network

    return install


async def test_redirect_to_an_internal_address_is_refused(real_client, registry):
    network = real_client(_redirect("http://interno.esempio.it/gtfs.zip"))
    result = await call(registry, operazione="fermate", feed_url=FEED)
    assert result.is_error and text(result) == mcp_tools.E_INTERNAL
    assert network.connected == ["93.184.216.34"]  # il secondo salto non è mai partito


@pytest.mark.parametrize("target", ["http://127.0.0.1/x.zip", "http://169.254.169.254/latest", "http://[::1]/x"])
async def test_redirect_to_a_literal_internal_address_is_refused(real_client, registry, target):
    network = real_client(_redirect(target))
    result = await call(registry, operazione="fermate", feed_url=FEED)
    assert result.is_error and text(result) == mcp_tools.E_INTERNAL
    assert network.connected == ["93.184.216.34"]


async def test_a_feed_that_resolves_to_an_internal_address_is_refused(real_client, registry):
    network = real_client(_ok(_stops_zip(1)))
    result = await call(registry, operazione="fermate", feed_url="https://interno.esempio.it/gtfs.zip")
    assert result.is_error and text(result) == mcp_tools.E_INTERNAL
    assert network.connected == []


async def test_the_real_path_reads_a_feed(real_client, registry):
    real_client(_ok(_stops_zip(2)))
    result = await call(registry, operazione="fermate", feed_url=FEED)
    assert not result.is_error, text(result)
    assert result.structured_content["totale"] == 2


async def test_the_real_path_stops_a_huge_body(monkeypatch, real_client, registry):
    monkeypatch.setattr(mcp_tools, "MAX_ZIP_BYTES", 1000)
    real_client(_ok(b"x" * 5000))
    result = await call(registry, operazione="fermate", feed_url=FEED)
    assert result.is_error and "troppo grande" in text(result)
