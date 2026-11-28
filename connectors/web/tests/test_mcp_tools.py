"""Lo strumento ``web``: ricerca (SearXNG) e lettura di pagine; solo risposte simulate, niente rete."""

from __future__ import annotations

from contextlib import AsyncExitStack

import httpx
import pytest
from od_connectors_toolkit import ToolRegistry, net, safe_client

from opendata_web import mcp_tools

SEARX = "http://searxng.interno:8080"


@pytest.fixture
def calls(monkeypatch):
    """Ogni lettura di pagina passa da ``safe_client``: lo sostituisco con un client che pytest-httpx intercetta."""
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
    return await registry.call_tool("web", arguments)


def text(result) -> str:
    return result.content[0].text


def test_registration_metadata(registry):
    (tool,) = registry.list_tools()
    assert tool.name == "web"
    assert tool.meta == {"source": "web", "libraries": ["opendata-web"], "accepts_urls": True,
                         "temi": ["dati-aperti"]}
    assert tool.input_schema["properties"]["operazione"]["enum"] == ["cerca", "leggi"]


async def test_web_cerca_without_searxng(monkeypatch, registry, calls):
    monkeypatch.delenv("SEARXNG_BASE_URL", raising=False)
    result = await call(registry, operazione="cerca", testo="comune di bari")
    assert result.is_error
    assert text(result) == "La ricerca web non è configurata su questo server."


async def test_web_cerca_returns_slim_hits(monkeypatch, httpx_mock, registry, calls):
    monkeypatch.setenv("SEARXNG_BASE_URL", SEARX)
    httpx_mock.add_response(json={"results": [
        {"title": "Bari", "url": "https://www.comune.bari.it/x", "content": "c" * 500, "engine": "g"},
        {"title": "Strano", "url": "javascript:alert(1)", "content": "no"},
        {"title": "Due", "url": "http://esempio.it/2", "publishedDate": "2024-03-01"},
    ]})
    result = await call(registry, operazione="cerca", testo="comune di bari", limit=5)
    assert not result.is_error, text(result)
    (request,) = httpx_mock.get_requests()
    assert request.url.host == "searxng.interno" and request.url.params["q"] == "comune di bari"
    data = result.structured_content
    assert [r["url"] for r in data["risultati"]] == ["https://www.comune.bari.it/x", "http://esempio.it/2"]
    assert len(data["risultati"][0]["estratto"]) == 300
    assert data["source_label"] == "Ricerca web (SearXNG)"
    assert data["source_url"] is None and data["measured_at"] is None
    assert calls == []  # il motore di ricerca è dell'operatore, non un indirizzo scelto da chi chiama


async def test_web_cerca_limit(monkeypatch, httpx_mock, registry):
    monkeypatch.setenv("SEARXNG_BASE_URL", SEARX)
    httpx_mock.add_response(json={"results": [{"title": str(i), "url": f"https://e.it/{i}"} for i in range(10)]})
    result = await call(registry, operazione="cerca", testo="x", limit=3)
    assert len(result.structured_content["risultati"]) == 3
    too_many = await call(registry, operazione="cerca", testo="x", limit=21)
    assert too_many.is_error and "il limite va da 1 a 20" in text(too_many)


async def test_web_cerca_search_failure_is_italian(monkeypatch, httpx_mock, registry):
    monkeypatch.setenv("SEARXNG_BASE_URL", SEARX)
    httpx_mock.add_response(status_code=502, text="SEGRETO-INTERNO")
    result = await call(registry, operazione="cerca", testo="x")
    assert result.is_error and "SEGRETO-INTERNO" not in text(result) and "ricerca" in text(result)


async def test_web_leggi_goes_through_safe_client(httpx_mock, calls, registry):
    httpx_mock.add_response(text="<html>ciao</html>", headers={"content-type": "text/html"})
    result = await call(registry, operazione="leggi", url="https://www.comune.bari.it/pagina")
    assert not result.is_error, text(result)
    assert len(calls) == 1
    data = result.structured_content
    assert data["contenuto"] == "<html>ciao</html>" and data["troncato"] is False
    assert data["tipo_contenuto"] == "text/html"
    assert data["source_label"] == "www.comune.bari.it"
    assert data["source_url"] == "https://www.comune.bari.it/pagina"
    assert data["measured_at"] is None


async def test_web_leggi_reports_the_final_url_after_redirects(httpx_mock, calls, registry):
    httpx_mock.add_response(url="https://a.it/vecchia", status_code=301, headers={"location": "https://b.it/nuova"})
    httpx_mock.add_response(url="https://b.it/nuova", text="ok")
    result = await call(registry, operazione="leggi", url="https://a.it/vecchia")
    assert result.structured_content["source_url"] == "https://b.it/nuova"
    assert len(calls) == 1  # il redirect lo segue lo stesso client


@pytest.mark.parametrize("url", ["file:///etc/passwd", "http://127.0.0.1/", "http://localhost:8080/", "ftp://a.it/x",
                                 "https://utente:pw@a.it/"])
async def test_web_leggi_rejects_bad_urls(registry, url):
    result = await call(registry, operazione="leggi", url=url)
    assert result.is_error
    assert "/etc/passwd" not in text(result) and "pw" not in text(result)


async def test_web_leggi_refuses_internal_addresses_at_connection_time(httpx_mock, registry, monkeypatch):
    async def resolver(host, port):
        return ["10.1.2.3"]

    monkeypatch.setattr(mcp_tools, "safe_client", lambda **kw: safe_client(_resolver=resolver, **kw))
    result = await call(registry, operazione="leggi", url="https://sito.esempio.it/x")
    assert result.is_error and text(result) == "L'indirizzo non può puntare a una rete interna."
    assert not httpx_mock.get_requests()


async def test_web_leggi_stops_a_huge_body(monkeypatch, httpx_mock, calls, registry):
    monkeypatch.setattr(net, "MAX_BODY_BYTES", 1000)
    httpx_mock.add_response(content=b"x" * 5000)
    result = await call(registry, operazione="leggi", url="https://a.it/grande")
    assert result.is_error and "troppo grande" in text(result)


async def test_web_leggi_truncates_the_text_it_returns(httpx_mock, calls, registry):
    httpx_mock.add_response(content=b"y" * (600 * 1024))
    result = await call(registry, operazione="leggi", url="https://a.it/lunga")
    data = result.structured_content
    assert data["troncato"] is True and data["dimensione_byte"] == 600 * 1024
    assert len(data["contenuto"]) == 512 * 1024


async def test_web_leggi_site_error_is_italian(httpx_mock, calls, registry):
    httpx_mock.add_response(status_code=404, text="SEGRETO-INTERNO")
    result = await call(registry, operazione="leggi", url="https://a.it/assente")
    assert result.is_error and "SEGRETO-INTERNO" not in text(result) and "pagina" in text(result)
