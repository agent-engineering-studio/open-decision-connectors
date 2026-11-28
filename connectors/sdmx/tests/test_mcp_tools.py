"""Lo strumento ``statistiche``: il client SDMX è sostituito, niente rete."""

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
    return await registry.call_tool("statistiche", arguments)


def text(result) -> str:
    return result.content[0].text


def test_tool_is_statistiche_with_one_theme(registry):
    (tool,) = registry.list_tools()
    assert tool.name == "statistiche"
    assert tool.meta == {"source": "statistiche", "libraries": ["opendata-sdmx"], "accepts_urls": False,
                         "temi": ["popolazione"]}
    assert tool.input_schema["properties"]["operazione"]["enum"] == ["cerca", "dettaglio", "dati"]
    assert "portale" not in tool.input_schema["properties"]
    agenzia = tool.input_schema["properties"]["agenzia"]
    assert agenzia["enum"] == ["istat", "eurostat", "ocse"]


async def test_cerca_filters_and_limits(monkeypatch, registry):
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


async def test_cerca_respects_limit(monkeypatch, registry):
    async def get_json(self, path, *, params=None, cache=True):
        return FLOWS

    monkeypatch.setattr(SdmxClient, "get_json", get_json)
    result = await call(registry, operazione="cerca", testo="1", limit=1)
    assert len(result.structured_content["risultati"]) == 1


async def test_dettaglio_lists_dimensions(monkeypatch, registry):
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


async def test_dettaglio_survives_missing_constraints(monkeypatch, registry):
    async def get_json(self, path, *, params=None, cache=True):
        if path.startswith("availableconstraint"):
            raise SdmxError("HTTP 500")
        return FLOWS

    monkeypatch.setattr(SdmxClient, "get_json", get_json)
    result = await call(registry, operazione="dettaglio", dataflow_id="22_289")
    assert not result.is_error and result.structured_content["dimensioni"] is None


async def test_dettaglio_unknown_dataflow(monkeypatch, registry):
    async def get_json(self, path, *, params=None, cache=True):
        return {"data": {"dataflows": []}}

    monkeypatch.setattr(SdmxClient, "get_json", get_json)
    result = await call(registry, operazione="dettaglio", dataflow_id="nope")
    assert result.is_error and "non trovato" in text(result)


async def test_dati_passes_periods(monkeypatch, registry):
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


async def test_dati_truncates_big_csv(monkeypatch, registry):
    async def get_csv(self, path, *, params=None):
        return "x" * 130_000

    monkeypatch.setattr(SdmxClient, "get_csv", get_csv)
    result = await call(registry, operazione="dati", dataflow_id="22_289")
    data = result.structured_content
    assert data["troncato"] is True and data["dimensione_caratteri"] == 130_000
    assert "troncato" in data["csv"][-300:]


@pytest.mark.parametrize("field,value", [("da", "2020-Q1"), ("a", "20"), ("da", "2020-1-1"), ("da", "x")])
async def test_dati_rejects_bad_periods(registry, field, value):
    result = await call(registry, operazione="dati", dataflow_id="22_289", **{field: value})
    assert result.is_error
    assert "serve un periodo AAAA, AAAA-MM o AAAA-MM-GG" in text(result)


@pytest.mark.parametrize("period", ["2020", "2020-05", "2020-05-31"])
async def test_dati_accepts_periods(monkeypatch, registry, period):
    async def get_csv(self, path, *, params=None):
        return "ok"

    monkeypatch.setattr(SdmxClient, "get_csv", get_csv)
    result = await call(registry, operazione="dati", dataflow_id="22_289", da=period)
    assert not result.is_error, text(result)


async def test_rejects_odd_identifiers_and_ultimi(registry):
    for args in ({"dataflow_id": "../x"}, {"dataflow_id": "a/b"}, {"dataflow_id": "22_289", "chiave": "a/../b"},
                 {"dataflow_id": "22_289", "ultimi": 0}, {"dataflow_id": "22_289", "ultimi": 21}):
        result = await call(registry, operazione="dati", **args)
        assert result.is_error, args


async def test_has_no_base_url_parameter(registry):
    result = await call(registry, operazione="cerca", testo="x", base_url="http://10.0.0.1")
    assert result.is_error and "«base_url» non è previsto" in text(result)


async def test_source_error_is_italian(monkeypatch, registry):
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

    def new_http_client(timeout=60.0, verify=None):
        client = real(transport=httpx.MockTransport(handler), follow_redirects=True, max_redirects=3,
                      timeout=timeout)
        client.requested_verify = verify
        made.append(client)
        return client

    monkeypatch.setattr(SdmxClient, "new_http_client", staticmethod(new_http_client))
    return made


async def test_reads_through_the_capped_client(monkeypatch, registry):
    import gzip

    bomb = gzip.compress(b"x" * 50_000_000)
    serve(monkeypatch, lambda r: httpx.Response(200, content=bomb, headers={"content-encoding": "gzip"}))
    result = await call(registry, operazione="dati", dataflow_id="22_289")
    assert result.is_error and "troppo grande" in text(result)


async def test_small_response_still_works_and_client_is_closed(monkeypatch, registry):
    made = serve(monkeypatch, lambda r: httpx.Response(200, text="A,B\n1,2\n"))
    result = await call(registry, operazione="dati", dataflow_id="22_289")
    assert not result.is_error, text(result)
    assert result.structured_content["csv"] == "A,B\n1,2\n"
    assert made and made[0].is_closed


async def test_redirect_body_is_not_read(monkeypatch, registry):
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


# --- le tre agenzie --------------------------------------------------------------------------------------------

EUROSTAT_BASE = "https://eurostat.example/sdmx/2.1"
OECD_BASE = "https://oecd.example/public/rest"
OECD_FLOWS = {"data": {"dataflows": [
    {"id": "DSD_STES@DF_CLI", "agencyID": "OECD.SDD.STES", "version": "4.1",
     "names": {"en": "Composite leading indicators"}},
    {"id": "DSD_X@DF_X", "agencyID": "OECD.ELS", "version": "1.0", "names": {"en": "Other"}},
]}}


def spy(monkeypatch, payload=FLOWS, csv="A,B\n1,2\n"):
    seen = []

    async def get_json(self, path, *, params=None, cache=True):
        seen.append((self._base, path))
        return payload

    async def get_csv(self, path, *, params=None):
        seen.append((self._base, path))
        return csv

    monkeypatch.setattr(SdmxClient, "get_json", get_json)
    monkeypatch.setattr(SdmxClient, "get_csv", get_csv)
    return seen


async def test_default_agency_is_istat(monkeypatch, registry):
    seen = spy(monkeypatch)
    result = await call(registry, operazione="cerca", testo="popolazione")
    assert not result.is_error, text(result)
    assert seen == [(BASE, "dataflow/IT1")] and result.structured_content["source_label"] == "ISTAT"


async def test_eurostat_uses_operator_base(monkeypatch, registry):
    monkeypatch.setenv("EUROSTAT_SDMX_BASE_URL", EUROSTAT_BASE)
    seen = spy(monkeypatch)
    result = await call(registry, operazione="cerca", testo="popolazione", agenzia="eurostat")
    assert not result.is_error, text(result)
    assert seen == [(EUROSTAT_BASE, "dataflow/ESTAT")]
    data = result.structured_content
    assert data["source_label"] == "Eurostat" and data["source_url"] == f"{EUROSTAT_BASE}/dataflow/ESTAT"


async def test_agency_base_defaults_when_operator_sets_nothing(monkeypatch, registry):
    monkeypatch.delenv("EUROSTAT_SDMX_BASE_URL", raising=False)
    monkeypatch.delenv("OECD_SDMX_BASE_URL", raising=False)
    seen = spy(monkeypatch)
    await call(registry, operazione="cerca", testo="x", agenzia="eurostat")
    await call(registry, operazione="cerca", testo="x", agenzia="ocse")
    assert seen == [("https://ec.europa.eu/eurostat/api/dissemination/sdmx/2.1", "dataflow/ESTAT"),
                    ("https://sdmx.oecd.org/public/rest", "dataflow/all")]


async def test_ocse_lists_all_and_returns_agency_ids(monkeypatch, registry):
    monkeypatch.setenv("OECD_SDMX_BASE_URL", OECD_BASE)
    seen = spy(monkeypatch, OECD_FLOWS)
    result = await call(registry, operazione="cerca", testo="leading", agenzia="ocse")
    assert not result.is_error, text(result)
    assert seen == [(OECD_BASE, "dataflow/all")]
    data = result.structured_content
    assert [r["id"] for r in data["risultati"]] == ["OECD.SDD.STES,DSD_STES@DF_CLI"]
    assert data["risultati"][0]["url"] == f"{OECD_BASE}/dataflow/OECD.SDD.STES/DSD_STES@DF_CLI"
    assert data["source_label"] == "OCSE"


async def test_ocse_id_round_trip(monkeypatch, registry):
    monkeypatch.setenv("OECD_SDMX_BASE_URL", OECD_BASE)
    seen = spy(monkeypatch, OECD_FLOWS)
    listed = await call(registry, operazione="cerca", testo="leading", agenzia="ocse")
    flow_id = listed.structured_content["risultati"][0]["id"]
    seen.clear()
    detail = await call(registry, operazione="dettaglio", dataflow_id=flow_id, agenzia="ocse")
    assert not detail.is_error, text(detail)
    assert seen[0] == (OECD_BASE, "dataflow/OECD.SDD.STES/DSD_STES@DF_CLI/latest")
    assert seen[1] == (OECD_BASE, "availableconstraint/DSD_STES@DF_CLI/all/all")
    seen.clear()
    data = await call(registry, operazione="dati", dataflow_id=flow_id, agenzia="ocse")
    assert not data.is_error, text(data)
    assert seen == [(OECD_BASE, "data/OECD.SDD.STES,DSD_STES@DF_CLI,latest/all")]
    assert data.structured_content["source_url"].startswith(f"{OECD_BASE}/data/OECD.SDD.STES,DSD_STES@DF_CLI,latest/all")


async def test_ocse_dati_with_key(monkeypatch, registry):
    seen = spy(monkeypatch)
    await call(registry, operazione="dati", dataflow_id="OECD.SDD.STES,DSD_STES@DF_CLI", chiave="ITA.M", agenzia="ocse")
    assert seen[0][1] == "data/OECD.SDD.STES,DSD_STES@DF_CLI,latest/ITA.M"


@pytest.mark.parametrize("agenzia", ["istat", "eurostat"])
@pytest.mark.parametrize("operazione", ["dettaglio", "dati"])
async def test_comma_refused_outside_ocse(monkeypatch, registry, agenzia, operazione):
    seen = spy(monkeypatch)
    result = await call(registry, operazione=operazione, dataflow_id="A,B", agenzia=agenzia)
    assert result.is_error and "serve l'identificativo di un dataflow" in text(result)
    assert seen == []


@pytest.mark.parametrize("flow", ["A,", ",B", "A,B,C", "A,B/../x", "A,B?x=1", "A, B", "A,b c", "../x,B"])
async def test_ocse_id_is_strictly_validated(monkeypatch, registry, flow):
    seen = spy(monkeypatch)
    result = await call(registry, operazione="dati", dataflow_id=flow, agenzia="ocse")
    assert result.is_error and "serve l'identificativo di un dataflow" in text(result)
    assert seen == []


async def test_unknown_agency_refused_before_source(monkeypatch, registry):
    seen = spy(monkeypatch)
    for value in ("insee", "https://evil.example", "IT1"):
        result = await call(registry, operazione="cerca", testo="x", agenzia=value)
        assert result.is_error and "l'agenzia è istat, eurostat o ocse" in text(result), value
    assert seen == []


async def test_tls_verified_for_eurostat_and_ocse(monkeypatch, registry):
    monkeypatch.setattr(sdmx_client, "VERIFY_SSL", False)  # ISTAT_VERIFY_SSL=false
    made = serve(monkeypatch, lambda r: httpx.Response(200, text="A,B\n1,2\n"))
    for agenzia in ("istat", "eurostat", "ocse"):
        result = await call(registry, operazione="dati", dataflow_id="22_289", agenzia=agenzia)
        assert not result.is_error, text(result)
    assert [c.requested_verify for c in made] == [False, True, True]


async def test_istat_verify_follows_the_library_setting(monkeypatch, registry):
    monkeypatch.setattr(sdmx_client, "VERIFY_SSL", True)
    made = serve(monkeypatch, lambda r: httpx.Response(200, text="ok"))
    await call(registry, operazione="dati", dataflow_id="22_289")
    assert made[0].requested_verify is True


async def test_real_http_client_verifies_by_default():
    client = SdmxClient.new_http_client(verify=True)
    try:
        assert client._transport._pool._ssl_context.verify_mode.name == "CERT_REQUIRED"
    finally:
        await client.aclose()


@pytest.mark.parametrize("agenzia", ["eurostat", "ocse"])
async def test_body_capped(monkeypatch, registry, agenzia):
    import gzip

    bomb = gzip.compress(b"x" * 50_000_000)
    serve(monkeypatch, lambda r: httpx.Response(200, content=bomb, headers={"content-encoding": "gzip"}))
    result = await call(registry, operazione="dati", dataflow_id="22_289", agenzia=agenzia)
    assert result.is_error and "troppo grande" in text(result)


async def test_source_error_names_the_agency(monkeypatch, registry):
    async def get_json(self, path, *, params=None, cache=True):
        raise SdmxError("HTTP 500 SEGRETO")

    monkeypatch.setattr(SdmxClient, "get_json", get_json)
    result = await call(registry, operazione="cerca", testo="x", agenzia="ocse")
    assert result.is_error and "SEGRETO" not in text(result) and "OCSE" in text(result)
