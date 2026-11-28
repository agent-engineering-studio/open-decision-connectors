"""Lo strumento ``istat``: il client SDMX è sostituito, niente rete."""

from __future__ import annotations

from contextlib import AsyncExitStack

import httpx
import pytest
from od_connectors_toolkit import ToolRegistry
from opendata_sdmx import SdmxClient, SdmxError

from opendata_sdmx import client as sdmx_client
from opendata_sdmx import mcp_tools

BASE = "https://esploradati.istat.it/SDMXWS/rest"

FLOWS = {"data": {"dataflows": [
    {"id": "22_289", "agencyID": "IT1", "version": "1.0", "names": {"it": "Popolazione residente", "en": "Resident population"}},
    {"id": "101_12", "agencyID": "IT1", "version": "1.0", "names": {"it": "Occupati", "en": "Employed"}},
    {"id": "55_1", "agencyID": "IT1", "version": "1.0", "names": {"it": "Imprese", "en": "Firms"}},
]}}
CONSTRAINTS = {"data": {"contentConstraints": [{"cubeRegions": [{"keyValues": [
    {"id": "FREQ", "values": ["A", "M"]},
    {"id": "REF_AREA", "values": [f"IT{i}" for i in range(80)]},
]}]}]}}


@pytest.fixture(autouse=True)
def no_disk_cache(monkeypatch):
    """Nessuna cache su disco né in memoria condivisa tra un test e l'altro."""
    monkeypatch.setattr(sdmx_client, "PERSISTENT_CACHE_DIR", "")
    SdmxClient._cache.clear()


@pytest.fixture
def registry():
    reg = ToolRegistry()
    mcp_tools.register_tools(reg, AsyncExitStack())
    return reg


async def call(registry, **arguments):
    return await registry.call_tool("istat", arguments)


def text(result) -> str:
    return result.content[0].text


def test_registration_metadata(registry):
    (tool,) = registry.list_tools()
    assert tool.name == "istat"
    assert tool.meta == {"source": "istat", "libraries": ["opendata-sdmx"], "accepts_urls": False,
                         "temi": ["popolazione"]}
    assert tool.input_schema["properties"]["operazione"]["enum"] == ["cerca", "dettaglio", "dati"]
    assert "portale" not in tool.input_schema["properties"]


async def test_istat_cerca_filters_and_limits(monkeypatch, registry):
    paths = []

    async def get_json(self, path, *, params=None, cache=True):
        paths.append(path)
        return FLOWS

    monkeypatch.setattr(SdmxClient, "get_json", get_json)
    result = await call(registry, operazione="cerca", testo="popolazione", limit=5)
    assert not result.is_error, text(result)
    data = result.structured_content
    assert paths == ["dataflow/IT1"]
    assert [r["id"] for r in data["risultati"]] == ["22_289"]
    assert data["risultati"][0]["url"] == f"{BASE}/dataflow/IT1/22_289"
    assert data["totale_catalogo"] == 3 and data["trovati"] == 1
    assert data["source_label"] == "ISTAT"
    assert data["source_url"] == f"{BASE}/dataflow/IT1" and data["measured_at"] is None


async def test_istat_cerca_respects_limit(monkeypatch, registry):
    async def get_json(self, path, *, params=None, cache=True):
        return FLOWS

    monkeypatch.setattr(SdmxClient, "get_json", get_json)
    result = await call(registry, operazione="cerca", testo="1", limit=1)
    assert len(result.structured_content["risultati"]) == 1


async def test_istat_dettaglio_lists_dimensions(monkeypatch, registry):
    seen = []

    async def get_json(self, path, *, params=None, cache=True):
        seen.append((path, params))
        return CONSTRAINTS if path.startswith("availableconstraint") else FLOWS

    monkeypatch.setattr(SdmxClient, "get_json", get_json)
    result = await call(registry, operazione="dettaglio", dataflow_id="22_289")
    assert not result.is_error, text(result)
    data = result.structured_content
    assert seen[0][0] == "dataflow/IT1/22_289/latest"
    assert seen[1] == ("availableconstraint/22_289/all/all", {"mode": "available"})
    freq, area = data["dimensioni"]
    assert freq == {"id": "FREQ", "totale_valori": 2, "valori": ["A", "M"], "troncato": False}
    assert area["totale_valori"] == 80 and len(area["valori"]) == 50 and area["troncato"] is True
    assert data["dataflow"]["id"] == "22_289"
    assert data["source_url"] == f"{BASE}/dataflow/IT1/22_289"


async def test_istat_dettaglio_survives_missing_constraints(monkeypatch, registry):
    async def get_json(self, path, *, params=None, cache=True):
        if path.startswith("availableconstraint"):
            raise SdmxError("HTTP 500")
        return FLOWS

    monkeypatch.setattr(SdmxClient, "get_json", get_json)
    result = await call(registry, operazione="dettaglio", dataflow_id="22_289")
    assert not result.is_error and result.structured_content["dimensioni"] is None


async def test_istat_dettaglio_unknown_dataflow(monkeypatch, registry):
    async def get_json(self, path, *, params=None, cache=True):
        return {"data": {"dataflows": []}}

    monkeypatch.setattr(SdmxClient, "get_json", get_json)
    result = await call(registry, operazione="dettaglio", dataflow_id="nope")
    assert result.is_error and "non trovato" in text(result)


async def test_istat_dati_passes_periods(monkeypatch, registry):
    seen = {}

    async def get_csv(self, path, *, params=None):
        seen.update(path=path, params=params)
        return "A,B\n1,2\n"

    monkeypatch.setattr(SdmxClient, "get_csv", get_csv)
    result = await call(registry, operazione="dati", dataflow_id="22_289", chiave="A.IT1.", da="2020", a="2023",
                        ultimi=3)
    assert not result.is_error, text(result)
    assert seen["path"] == "data/22_289/A.IT1."
    assert seen["params"] == {"startPeriod": "2020", "endPeriod": "2023", "lastNObservations": 3}
    data = result.structured_content
    assert data["csv"] == "A,B\n1,2\n" and data["troncato"] is False
    assert data["source_url"].startswith(f"{BASE}/data/22_289/A.IT1.?")
    assert "startPeriod=2020" in data["source_url"] and "lastNObservations=3" in data["source_url"]


async def test_istat_dati_truncates_big_csv(monkeypatch, registry):
    async def get_csv(self, path, *, params=None):
        return "x" * 130_000

    monkeypatch.setattr(SdmxClient, "get_csv", get_csv)
    result = await call(registry, operazione="dati", dataflow_id="22_289")
    data = result.structured_content
    assert data["troncato"] is True and data["dimensione_caratteri"] == 130_000
    assert "troncato" in data["csv"][-300:]


@pytest.mark.parametrize("field,value", [("da", "2020-Q1"), ("a", "20"), ("da", "2020-1-1"), ("da", "x")])
async def test_istat_dati_rejects_bad_periods(registry, field, value):
    result = await call(registry, operazione="dati", dataflow_id="22_289", **{field: value})
    assert result.is_error
    assert "serve un periodo AAAA, AAAA-MM o AAAA-MM-GG" in text(result)


@pytest.mark.parametrize("period", ["2020", "2020-05", "2020-05-31"])
async def test_istat_dati_accepts_periods(monkeypatch, registry, period):
    async def get_csv(self, path, *, params=None):
        return "ok"

    monkeypatch.setattr(SdmxClient, "get_csv", get_csv)
    result = await call(registry, operazione="dati", dataflow_id="22_289", da=period)
    assert not result.is_error, text(result)


async def test_istat_rejects_odd_identifiers_and_ultimi(registry):
    for args in ({"dataflow_id": "../x"}, {"dataflow_id": "a/b"}, {"dataflow_id": "22_289", "chiave": "a/../b"},
                 {"dataflow_id": "22_289", "ultimi": 0}, {"dataflow_id": "22_289", "ultimi": 21}):
        result = await call(registry, operazione="dati", **args)
        assert result.is_error, args


async def test_istat_has_no_base_url_parameter(registry):
    result = await call(registry, operazione="cerca", testo="x", base_url="http://10.0.0.1")
    assert result.is_error and "«base_url» non è previsto" in text(result)


async def test_istat_source_error_is_italian(monkeypatch, registry):
    async def get_json(self, path, *, params=None, cache=True):
        raise SdmxError("HTTP 500 SEGRETO")

    monkeypatch.setattr(SdmxClient, "get_json", get_json)
    result = await call(registry, operazione="cerca", testo="x")
    assert result.is_error and "SEGRETO" not in text(result) and "ISTAT" in text(result)


# --- ogni lettura passa dal tetto, redirect compresi ---------------------------------------------------------


def serve(monkeypatch, handler):
    """Il client della libreria con la sua verifica TLS, ma su un trasporto simulato; restituisce i client creati."""
    made = []
    real = httpx.AsyncClient

    def new_http_client(timeout=60.0):
        client = real(transport=httpx.MockTransport(handler), follow_redirects=True, max_redirects=3,
                      timeout=timeout)
        made.append(client)
        return client

    monkeypatch.setattr(SdmxClient, "new_http_client", staticmethod(new_http_client))
    return made


async def test_istat_reads_through_the_capped_client(monkeypatch, registry):
    import gzip

    bomb = gzip.compress(b"x" * 50_000_000)
    serve(monkeypatch, lambda r: httpx.Response(200, content=bomb, headers={"content-encoding": "gzip"}))
    result = await call(registry, operazione="dati", dataflow_id="22_289")
    assert result.is_error and "troppo grande" in text(result)


async def test_istat_small_response_still_works_and_client_is_closed(monkeypatch, registry):
    made = serve(monkeypatch, lambda r: httpx.Response(200, text="A,B\n1,2\n"))
    result = await call(registry, operazione="dati", dataflow_id="22_289")
    assert not result.is_error, text(result)
    assert result.structured_content["csv"] == "A,B\n1,2\n"
    assert made and made[0].is_closed


async def test_istat_redirect_body_is_not_read(monkeypatch, registry):
    class Never(httpx.AsyncByteStream):
        read = 0

        async def __aiter__(self):
            Never.read += 1
            yield b"x" * 10_000_000

    def handler(request):
        if request.url.path == "/SDMXWS/rest/data/22_289/all":
            return httpx.Response(301, headers={"location": f"{BASE}/data/22_289/altro"}, stream=Never())
        return httpx.Response(200, text="ok")

    serve(monkeypatch, handler)
    result = await call(registry, operazione="dati", dataflow_id="22_289")
    assert not result.is_error, text(result)
    assert result.structured_content["csv"] == "ok" and Never.read == 0
