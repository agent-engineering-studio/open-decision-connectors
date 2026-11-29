"""Lo strumento ``wikidata``: la libreria è sostituita (o la rete è simulata), niente rete vera."""

from __future__ import annotations

import re
from contextlib import AsyncExitStack

import pytest
from od_connectors_toolkit import ToolRegistry

from opendata_wikidata import mcp_tools
from opendata_wikidata.client import SPARQL_URL

DATI = {"qid": "Q54161", "label": "Gioia del Colle", "population": 26000, "area_km2": 206.5,
        "website": "https://www.comune.gioiadelcolle.ba.it", "license": "CC0 (wikidata.org)"}


@pytest.fixture
def registry():
    reg = ToolRegistry()
    mcp_tools.register_tools(reg, AsyncExitStack())
    return reg


async def call(registry, **arguments):
    return await registry.call_tool("wikidata", arguments)


def text(result) -> str:
    return result.content[0].text


def test_registration_metadata(registry):
    (tool,) = registry.list_tools()
    assert tool.name == "wikidata"
    assert tool.meta == {"source": "wikidata", "libraries": ["opendata-wikidata"], "accepts_urls": False,
                         "temi": ["popolazione"]}
    assert tool.input_schema["properties"]["operazione"]["enum"] == ["comune"]
    assert set(tool.input_schema["properties"]) == {"operazione", "cod_comune"}


async def test_wikidata_comune_found(monkeypatch, registry):
    seen = []

    async def fetch(*args, **kwargs):
        seen.append((args, kwargs))
        return dict(DATI)

    monkeypatch.setattr(mcp_tools, "fetch_comune", fetch)
    result = await call(registry, operazione="comune", cod_comune="072021")
    assert not result.is_error, text(result)
    assert seen == [(("072021",), {})]
    data = result.structured_content
    assert data["trovato"] is True and data["qid"] == "Q54161" and data["population"] == 26000
    assert data["source_label"] == "Wikidata (CC0)"
    assert data["source_url"] == "https://www.wikidata.org/wiki/Q54161" and data["measured_at"] is None


async def test_wikidata_not_found(monkeypatch, registry):
    async def fetch(cod):
        return None

    monkeypatch.setattr(mcp_tools, "fetch_comune", fetch)
    result = await call(registry, operazione="comune", cod_comune="072021")
    assert not result.is_error
    assert result.structured_content == {"trovato": False, "source_label": "Wikidata (CC0)",
                                         "source_url": None, "measured_at": None}


async def test_wikidata_ignores_a_qid_that_is_not_a_qid(monkeypatch, registry):
    async def fetch(cod):
        return {**DATI, "qid": "Q1/../../x?y=1#z"}

    monkeypatch.setattr(mcp_tools, "fetch_comune", fetch)
    data = (await call(registry, operazione="comune", cod_comune="072021")).structured_content
    assert data["source_url"] is None and data["trovato"] is True


@pytest.mark.parametrize("hostile", [
    '072021" } } UNION { ?s ?p ?o } #',
    '072021"; DROP',
    "0720\n21",
    "07202a",
    "72021",
    "072021 ",  # lo spazio finale è tolto: valido
])
async def test_wikidata_hostile_code_never_reaches_the_query(httpx_mock, registry, hostile):
    httpx_mock.add_response(url=re.compile(re.escape(SPARQL_URL) + r"\?.*"), json={"results": {"bindings": []}}, is_optional=True)
    result = await call(registry, operazione="comune", cod_comune=hostile)
    sent = [r.url.params.get("query", "") for r in httpx_mock.get_requests()]
    if hostile.strip() == "072021":
        assert not result.is_error and len(sent) == 1 and '"072021"' in sent[0]
    else:
        assert result.is_error and "«cod_comune»" in text(result)
        assert sent == []  # la query non è nemmeno costruita


async def test_wikidata_query_carries_only_the_validated_code(httpx_mock, registry):
    httpx_mock.add_response(url=re.compile(re.escape(SPARQL_URL) + r"\?.*"), json={"results": {"bindings": [
        {"item": {"value": "http://www.wikidata.org/entity/Q54161"}, "itemLabel": {"value": "Gioia del Colle"},
         "population": {"value": "26000"}}]}})
    result = await call(registry, operazione="comune", cod_comune="072021")
    assert not result.is_error, text(result)
    (request,) = httpx_mock.get_requests()
    assert 'wdt:P635 "072021"' in request.url.params["query"]
    assert result.structured_content["source_url"] == "https://www.wikidata.org/wiki/Q54161"


async def test_wikidata_rejects_unknown_parameter(registry):
    result = await call(registry, operazione="comune", cod_comune="072021", nome="Bari")
    assert result.is_error and "«nome» non è previsto" in text(result)


# --- l'errore della fonte non è «non trovato» ---------------------------------------------------------------

E_SOURCE = "Wikidata non ha risposto in modo utilizzabile."
PAGINA = re.compile(re.escape(SPARQL_URL) + r"\?.*")


@pytest.mark.parametrize("status", [429, 500, 503])
async def test_wikidata_outage_is_an_error_not_a_missing_comune(httpx_mock, registry, status):
    httpx_mock.add_response(url=PAGINA, status_code=status, text="SEGRETO-INTERNO")
    result = await call(registry, operazione="comune", cod_comune="072021")
    assert result.is_error and text(result) == E_SOURCE


async def test_wikidata_network_failure_is_an_error(httpx_mock, registry):
    import httpx

    httpx_mock.add_exception(httpx.ConnectError("giù"), url=PAGINA)
    result = await call(registry, operazione="comune", cod_comune="072021")
    assert result.is_error and text(result) == E_SOURCE


@pytest.mark.parametrize("body", [b"<html>manutenzione</html>", b"[]", b'{"results": "x"}',
                                  b'{"results": {"bindings": [{"population": {"value": "molti"}}]}}'])
async def test_wikidata_bad_payload_is_an_error(httpx_mock, registry, body):
    httpx_mock.add_response(url=PAGINA, content=body)
    result = await call(registry, operazione="comune", cod_comune="072021")
    assert result.is_error and text(result) == E_SOURCE


async def test_wikidata_empty_bindings_is_a_real_not_found(httpx_mock, registry):
    httpx_mock.add_response(url=PAGINA, json={"results": {"bindings": []}})
    result = await call(registry, operazione="comune", cod_comune="072021")
    assert not result.is_error and result.structured_content["trovato"] is False
