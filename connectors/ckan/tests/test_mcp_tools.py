"""Lo strumento ``cataloghi`` (CKAN, OpenDataSoft, Socrata): solo risposte simulate, niente rete."""

from __future__ import annotations

import json
from contextlib import AsyncExitStack
from urllib.parse import parse_qs

import httpx
import pytest
from od_connectors_toolkit import ToolRegistry, net, safe_client
from opendata_ckan import DEFAULT_BASE_URL as CKAN_DEFAULT
from opendata_opendatasoft import DEFAULT_BASE_URL as ODS_DEFAULT
from opendata_socrata import DEFAULT_BASE_URL as SOCRATA_DEFAULT

from opendata_ckan import mcp_tools

DEFAULTS = {"ckan": CKAN_DEFAULT, "opendatasoft": ODS_DEFAULT, "socrata": SOCRATA_DEFAULT}
HOST = {"ckan": "www.dati.gov.it", "opendatasoft": "public.opendatasoft.com", "socrata": "opendata.socrata.com"}


@pytest.fixture
def calls(monkeypatch):
    """Ogni connessione passa da ``safe_client``: lo sostituisco con un client che pytest-httpx intercetta."""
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
    return await registry.call_tool("cataloghi", arguments)


def text(result) -> str:
    return result.content[0].text


CKAN_SEARCH = {"success": True, "result": {"count": 1, "results": [
    {"id": "abc", "name": "rifiuti", "title": "Rifiuti", "notes": "x" * 500, "metadata_modified": "2024-05-02T10:00:00",
     "organization": {"name": "comune-bari"}, "tags": [{"name": "rifiuti"}], "resources": [{"id": "r1", "format": "CSV"}]}]}}
ODS_SEARCH = {"total_count": 1, "results": [{"dataset_id": "rifiuti", "metas": {"default": {"title": "Rifiuti"}}}]}
SOCRATA_SEARCH = {"resultSetSize": 1, "results": [{"resource": {"id": "abcd-1234", "name": "Rifiuti"}}]}
RESPONSES = {"ckan": CKAN_SEARCH, "opendatasoft": ODS_SEARCH, "socrata": SOCRATA_SEARCH}


def test_registration_metadata(registry):
    (tool,) = registry.list_tools()
    assert tool.name == "cataloghi"
    meta = tool.meta
    assert meta["libraries"] == ["opendata-ckan", "opendata-opendatasoft", "opendata-socrata"]
    assert meta["accepts_urls"] is True
    assert meta["temi"] == ["dati-aperti"]
    props = tool.input_schema["properties"]
    assert props["operazione"]["enum"] == ["cerca", "dettaglio", "righe"]
    assert props["piattaforma"]["enum"] == ["ckan", "opendatasoft", "socrata"]


@pytest.mark.parametrize("piattaforma", ["ckan", "opendatasoft", "socrata"])
async def test_cataloghi_cerca_uses_the_default_portal(httpx_mock, calls, registry, piattaforma):
    httpx_mock.add_response(json=RESPONSES[piattaforma])
    result = await call(registry, operazione="cerca", piattaforma=piattaforma, testo="rifiuti", limit=3)
    assert not result.is_error, text(result)
    (request,) = httpx_mock.get_requests()
    assert request.url.host == HOST[piattaforma]
    assert len(calls) == 1  # una sola connessione, da safe_client
    data = result.structured_content
    assert data["totale"] == 1 and len(data["risultati"]) == 1
    assert data["source_label"].startswith(f"{ {'ckan': 'CKAN', 'opendatasoft': 'OpenDataSoft', 'socrata': 'Socrata'}[piattaforma] } (")
    assert HOST[piattaforma] in data["source_label"]
    assert data["source_url"].startswith(DEFAULTS[piattaforma].rstrip("/"))
    assert data["measured_at"] is None


async def test_cataloghi_cerca_ckan_passes_query_and_rows(httpx_mock, calls, registry):
    httpx_mock.add_response(json=CKAN_SEARCH)
    result = await call(registry, operazione="cerca", piattaforma="ckan", testo="rifiuti", limit=3)
    query = parse_qs(httpx_mock.get_requests()[0].url.query.decode())
    assert query["q"] == ["rifiuti"] and query["rows"] == ["3"]
    note = result.structured_content["risultati"][0]
    assert len(note["notes"]) <= 401  # descrizione accorciata


async def test_cataloghi_cerca_limit_is_at_most_20(registry):
    result = await call(registry, operazione="cerca", piattaforma="ckan", testo="x", limit=21)
    assert result.is_error
    assert "il limite va da 1 a 20" in text(result)


async def test_cataloghi_portale_is_used(httpx_mock, calls, registry):
    httpx_mock.add_response(json=CKAN_SEARCH)
    result = await call(registry, operazione="cerca", piattaforma="ckan", testo="x",
                        portale="https://dati.comune.bari.it")
    assert not result.is_error, text(result)
    (request,) = httpx_mock.get_requests()
    assert request.url.host == "dati.comune.bari.it"
    assert result.structured_content["source_label"] == "CKAN (dati.comune.bari.it)"


async def test_cataloghi_rejects_bad_portale(registry):
    result = await call(registry, operazione="cerca", piattaforma="ckan", testo="x", portale="file:///etc/passwd")
    assert result.is_error
    assert "serve un indirizzo http(s) assoluto senza credenziali" in text(result)
    assert "/etc/passwd" not in text(result)


async def test_cataloghi_rejects_internal_portale(registry):
    result = await call(registry, operazione="cerca", piattaforma="ckan", testo="x", portale="http://10.0.0.5")
    assert result.is_error
    assert "l'indirizzo non può puntare a una rete interna" in text(result)


async def test_cataloghi_per_operation_validation(registry):
    missing = await call(registry, operazione="dettaglio", piattaforma="ckan")
    assert missing.is_error and "manca «id»" in text(missing)
    extra = await call(registry, operazione="cerca", piattaforma="ckan", testo="x", id="abc")
    assert extra.is_error and "«id» non è previsto" in text(extra)
    bad = await call(registry, operazione="dettaglio", piattaforma="ckan", id="../../etc")
    assert bad.is_error and "serve l'identificativo" in text(bad)
    unknown = await call(registry, operazione="cerca", piattaforma="altro", testo="x")
    assert unknown.is_error


async def test_cataloghi_dettaglio_ckan(httpx_mock, calls, registry):
    httpx_mock.add_response(json={"success": True, "result": CKAN_SEARCH["result"]["results"][0]})
    result = await call(registry, operazione="dettaglio", piattaforma="ckan", id="rifiuti")
    assert not result.is_error, text(result)
    data = result.structured_content
    assert data["dataset"]["id"] == "abc"
    assert data["source_url"] == f"{CKAN_DEFAULT.rstrip('/')}/dataset/rifiuti"
    assert data["measured_at"] == "2024-05-02"
    assert parse_qs(httpx_mock.get_requests()[0].url.query.decode())["id"] == ["rifiuti"]


async def test_cataloghi_dettaglio_ods(httpx_mock, calls, registry):
    httpx_mock.add_response(json={"dataset_id": "rifiuti", "metas": {"default": {"title": "Rifiuti", "modified": "2023-11-01T08:00:00+00:00"}},
                                  "fields": [{"name": "anno", "type": "int", "label": "Anno"}]})
    result = await call(registry, operazione="dettaglio", piattaforma="opendatasoft", id="rifiuti")
    data = result.structured_content
    assert data["dataset"]["fields"][0]["name"] == "anno"
    assert data["source_url"] == f"{ODS_DEFAULT.rstrip('/')}/explore/dataset/rifiuti/"
    assert data["measured_at"] == "2023-11-01"


async def test_cataloghi_dettaglio_socrata(httpx_mock, calls, registry):
    httpx_mock.add_response(json={"id": "abcd-1234", "name": "Rifiuti", "rowsUpdatedAt": 1700000000,
                                  "columns": [{"name": "Anno", "fieldName": "anno", "dataTypeName": "number"}]})
    result = await call(registry, operazione="dettaglio", piattaforma="socrata", id="abcd-1234")
    data = result.structured_content
    assert data["dataset"]["columns"][0]["field_name"] == "anno"
    assert data["source_url"] == f"{SOCRATA_DEFAULT.rstrip('/')}/d/abcd-1234"
    assert data["measured_at"] == "2023-11-14"


async def test_cataloghi_righe_ckan(httpx_mock, calls, registry):
    httpx_mock.add_response(url=f"{CKAN_DEFAULT.rstrip('/')}/api/3/action/datastore_search",
                            json={"success": True, "result": {"total": 2, "fields": [], "records": [{"a": 1}, {"a": 2}]}})
    httpx_mock.add_response(json={"success": True, "result": {"last_modified": "2024-01-03T00:00:00"}})
    result = await call(registry, operazione="righe", piattaforma="ckan", id="11111111-2222", testo="bari", limit=2)
    assert not result.is_error, text(result)
    data = result.structured_content
    assert data["totale"] == 2 and data["righe"] == [{"a": 1}, {"a": 2}]
    body = json.loads(httpx_mock.get_requests()[0].content)
    assert body == {"resource_id": "11111111-2222", "limit": 2, "offset": 0, "q": "bari"}
    assert data["measured_at"] == "2024-01-03"


async def test_cataloghi_righe_ods_escapes_quotes(httpx_mock, calls, registry):
    httpx_mock.add_response(json={"total_count": 1, "results": [{"x": 1}]})
    httpx_mock.add_response(json={"dataset_id": "rifiuti", "metas": {"default": {"modified": "2023-11-01"}}})
    result = await call(registry, operazione="righe", piattaforma="opendatasoft", id="rifiuti",
                        testo='dati "aperti"')
    assert not result.is_error, text(result)
    query = parse_qs(httpx_mock.get_requests()[0].url.query.decode())
    assert query["where"] == ['search("dati \\"aperti\\"")']
    assert result.structured_content["righe"] == [{"x": 1}]


async def test_cataloghi_righe_socrata(httpx_mock, calls, registry):
    httpx_mock.add_response(json=[{"a": 1}])
    httpx_mock.add_response(json={"id": "abcd-1234", "rowsUpdatedAt": 1700000000})
    result = await call(registry, operazione="righe", piattaforma="socrata", id="abcd-1234", testo="bari")
    query = parse_qs(httpx_mock.get_requests()[0].url.query.decode())
    assert query["$q"] == ["bari"] and query["$limit"] == ["20"]
    assert result.structured_content["righe"] == [{"a": 1}]


async def test_cataloghi_righe_survives_a_failing_date_lookup(httpx_mock, calls, registry):
    httpx_mock.add_response(json=[{"a": 1}])
    httpx_mock.add_response(status_code=500, text="boom")
    result = await call(registry, operazione="righe", piattaforma="socrata", id="abcd-1234")
    assert not result.is_error and result.structured_content["measured_at"] is None


async def test_cataloghi_source_error_is_italian_and_fixed(httpx_mock, calls, registry):
    httpx_mock.add_response(status_code=500, text="SEGRETO-INTERNO")
    result = await call(registry, operazione="cerca", piattaforma="ckan", testo="x")
    assert result.is_error
    assert "SEGRETO-INTERNO" not in text(result)
    assert "portale" in text(result)


async def test_cataloghi_stops_a_huge_body(monkeypatch, httpx_mock, calls, registry):
    monkeypatch.setattr(net, "MAX_BODY_BYTES", 1000)
    httpx_mock.add_response(content=b"x" * 5000)
    result = await call(registry, operazione="cerca", piattaforma="ckan", testo="x")
    assert result.is_error
    assert "troppo grande" in text(result)


async def test_cataloghi_stops_a_huge_declared_length(monkeypatch, httpx_mock, calls, registry):
    monkeypatch.setattr(net, "MAX_BODY_BYTES", 1000)
    httpx_mock.add_response(json=CKAN_SEARCH, headers={"content-length": "999999"})
    result = await call(registry, operazione="cerca", piattaforma="ckan", testo="x")
    assert result.is_error and "troppo grande" in text(result)


async def test_cataloghi_never_uses_a_bare_httpx_client(httpx_mock, calls, registry, monkeypatch):
    """Anche la rete interna dietro un redirect resta fuori: il client vero rifiuta l'indirizzo."""
    def real(**kwargs):
        return safe_client(_resolver=_internal_resolver, **kwargs)

    async def _internal_resolver(host, port):
        return ["10.1.2.3"]

    monkeypatch.setattr(mcp_tools, "safe_client", real)
    result = await call(registry, operazione="cerca", piattaforma="ckan", testo="x",
                        portale="https://dati.esempio.it")
    assert result.is_error
    assert text(result) == "L'indirizzo non può puntare a una rete interna."
    assert not httpx_mock.get_requests()


def test_description_documents_the_search_limit(registry):
    (tool,) = registry.list_tools()
    assert "- cerca: Cerca dataset per testo in un portale (al massimo 20 risultati)." in tool.description
