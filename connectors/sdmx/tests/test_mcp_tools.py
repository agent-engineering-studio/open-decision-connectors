"""Lo strumento ``statistiche``: il client SDMX è sostituito, niente rete."""

from __future__ import annotations

from contextlib import AsyncExitStack
from pathlib import Path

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
    mcp_tools._CATALOGHI.clear()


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

    async def get_csv(self, path, *, params=None, labels=True):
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
    async def get_csv(self, path, *, params=None, labels=True):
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
    async def get_csv(self, path, *, params=None, labels=True):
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

    async def get_csv(self, path, *, params=None, labels=True):
        seen.append((self._base, path))
        return csv

    async def get_xml(self, path, *, params=None):
        seen.append((self._base, path))
        return (FIXTURES / "eurostat_dataflows_stubs.xml").read_text()

    monkeypatch.setattr(SdmxClient, "get_json", get_json)
    monkeypatch.setattr(SdmxClient, "get_xml", get_xml)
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
    assert seen == [(OECD_BASE, "data/OECD.SDD.STES,DSD_STES@DF_CLI,/all")]
    assert data.structured_content["source_url"].startswith(f"{OECD_BASE}/data/OECD.SDD.STES,DSD_STES@DF_CLI,/all")


async def test_ocse_dati_with_key(monkeypatch, registry):
    seen = spy(monkeypatch)
    await call(registry, operazione="dati", dataflow_id="OECD.SDD.STES,DSD_STES@DF_CLI", chiave="ITA.M", agenzia="ocse")
    assert seen[0][1] == "data/OECD.SDD.STES,DSD_STES@DF_CLI,/ITA.M"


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


# --- Eurostat serve le strutture solo in SDMX-ML (406 per SDMX-JSON): risposte vere, ridotte -------------------

FIXTURES = Path(__file__).parent / "fixtures"
EUROSTAT_API = "https://ec.europa.eu/eurostat/api/dissemination/sdmx/2.1"


def eurostat_server(monkeypatch, handler):
    """Il client vero della libreria su un trasporto simulato; restituisce le richieste ricevute."""
    seen = []

    def wrapped(request):
        seen.append(request)
        return handler(request)

    serve(monkeypatch, wrapped)
    monkeypatch.delenv("EUROSTAT_SDMX_BASE_URL", raising=False)
    return seen


def xml_response(name):
    return httpx.Response(200, content=(FIXTURES / name).read_bytes(),
                          headers={"content-type": "application/vnd.sdmx.structure+xml;version=2.1"})


async def test_eurostat_cerca_reads_sdmx_ml(monkeypatch, registry):
    seen = eurostat_server(monkeypatch, lambda r: xml_response("eurostat_dataflows_stubs.xml"))
    result = await call(registry, operazione="cerca", testo="housing", agenzia="eurostat")
    assert not result.is_error, text(result)
    assert seen[0].url.path.endswith("/dataflow/ESTAT") and seen[0].url.params["detail"] == "allstubs"
    assert seen[0].headers["accept"] == "application/vnd.sdmx.structure+xml;version=2.1"
    data = result.structured_content
    assert data["totale_catalogo"] == 3 and data["trovati"] == 1
    (flow,) = data["risultati"]
    assert flow["id"] == "CENS_91TYPL" and flow["agenzia"] == "ESTAT" and flow["versione"] == "1.0"
    assert flow["nome"] == "Housing units by type" and flow["nome_en"] == "Housing units by type"
    assert flow["url"] == f"{EUROSTAT_API}/dataflow/ESTAT/CENS_91TYPL"
    assert data["source_label"] == "Eurostat"
    assert set(flow) == {"id", "agenzia", "versione", "nome", "nome_en", "url"}


async def test_eurostat_dettaglio_reads_sdmx_ml_and_has_no_dimensions(monkeypatch, registry):
    seen = eurostat_server(monkeypatch, lambda r: xml_response("eurostat_dataflow_nama_10_gdp.xml"))
    result = await call(registry, operazione="dettaglio", dataflow_id="nama_10_gdp", agenzia="eurostat")
    assert not result.is_error, text(result)
    assert [r.url.path.rsplit("/sdmx/2.1/", 1)[1] for r in seen] == ["dataflow/ESTAT/nama_10_gdp/latest"]
    data = result.structured_content
    assert data["dataflow"]["id"] == "NAMA_10_GDP" and data["dataflow"]["versione"] == "1.0"
    assert data["dataflow"]["nome"].startswith("Gross domestic product")
    assert data["dimensioni"] is None and data["source_label"] == "Eurostat"


async def test_eurostat_dettaglio_unknown_dataflow(monkeypatch, registry):
    eurostat_server(monkeypatch, lambda r: httpx.Response(404, text="Not found"))
    result = await call(registry, operazione="dettaglio", dataflow_id="nope_zzz", agenzia="eurostat")
    assert result.is_error and "ESTAT" not in text(result) and "Eurostat" in text(result)


@pytest.mark.parametrize("body", [
    b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><m:Structure xmlns:m="urn:x">&a;</m:Structure>',
    b'<?xml version="1.0"?><!doctype x SYSTEM "http://evil.example/x.dtd"><x/>',
    b"<not xml",
    b"",
])
async def test_eurostat_refuses_doctype_entities_and_garbage(monkeypatch, registry, body):
    eurostat_server(monkeypatch, lambda r: httpx.Response(200, content=body))
    result = await call(registry, operazione="cerca", testo="x", agenzia="eurostat")
    assert result.is_error and "Eurostat non ha risposto in modo utilizzabile" in text(result)


async def test_eurostat_catalogue_is_cached_and_istat_ocse_still_use_json(monkeypatch, registry):
    seen = eurostat_server(monkeypatch, lambda r: xml_response("eurostat_dataflows_stubs.xml"))
    for _ in range(2):
        await call(registry, operazione="cerca", testo="housing", agenzia="eurostat")
    assert len(seen) == 1
    json_seen = spy(monkeypatch)
    await call(registry, operazione="cerca", testo="x", agenzia="istat")
    assert json_seen == [(BASE, "dataflow/IT1")]


async def test_eurostat_catalogue_may_exceed_the_default_cap_but_not_the_catalogue_cap(monkeypatch, registry):
    big = (FIXTURES / "eurostat_dataflows_stubs.xml").read_bytes().replace(
        b"</s:Dataflows>", b"<!-- " + b"x" * (6 * 1024 * 1024) + b" --></s:Dataflows>")
    eurostat_server(monkeypatch, lambda r: httpx.Response(200, content=big))
    result = await call(registry, operazione="cerca", testo="housing", agenzia="eurostat")
    assert not result.is_error, text(result)
    huge = b"<x>" + b"x" * (20 * 1024 * 1024) + b"</x>"
    eurostat_server(monkeypatch, lambda r: httpx.Response(200, content=huge))
    SdmxClient._cache.clear()
    mcp_tools._CATALOGHI.clear()
    result = await call(registry, operazione="cerca", testo="housing", agenzia="eurostat")
    assert result.is_error and "troppo grande" in text(result)


@pytest.mark.parametrize("chiave", ["..", ".", "...", "A..", ".."])
async def test_key_made_only_of_dots_is_refused(monkeypatch, registry, chiave):
    seen = spy(monkeypatch)
    for agenzia in ("istat", "ocse"):
        result = await call(registry, operazione="dati", dataflow_id="22_289", chiave=chiave, agenzia=agenzia)
        assert result.is_error == (set(chiave) == {"."}), (chiave, agenzia)
    assert len(seen) == 2 * (not set(chiave) == {"."})


async def test_at_sign_is_written_the_same_for_every_agency(monkeypatch, registry):
    seen = spy(monkeypatch)
    await call(registry, operazione="dati", dataflow_id="DSD@DF", agenzia="istat")
    await call(registry, operazione="dati", dataflow_id="DSD@DF", agenzia="eurostat")
    await call(registry, operazione="dati", dataflow_id="X,DSD@DF", agenzia="ocse")
    assert [p for _, p in seen] == ["data/DSD@DF/all", "data/DSD@DF/all", "data/X,DSD@DF,/all"]


async def test_ocse_data_path_has_an_empty_version(monkeypatch, registry):
    """«latest» al posto della versione dà 400 sull'OCSE (controllato dal vivo): la versione vuota vale l'ultima."""
    seen = spy(monkeypatch)
    await call(registry, operazione="dati", dataflow_id="OECD.SDD.STES,DSD_STES@DF_CLI", agenzia="ocse")
    assert seen == [("https://sdmx.oecd.org/public/rest", "data/OECD.SDD.STES,DSD_STES@DF_CLI,/all")]


async def test_eurostat_csv_is_requested_without_labels_and_xml_is_refused(monkeypatch, registry):
    accepts = []

    def handler(request):
        accepts.append(request.headers["accept"])
        if "labels=both" in request.headers["accept"]:
            return httpx.Response(200, text='<?xml version="1.0"?><m:GenericData/>')
        return httpx.Response(200, text="DATAFLOW,geo,OBS_VALUE\nESTAT:X(1.0),IT,1\n")

    serve(monkeypatch, handler)
    result = await call(registry, operazione="dati", dataflow_id="nama_10_gdp", agenzia="eurostat")
    assert not result.is_error, text(result)
    assert accepts == ["application/vnd.sdmx.data+csv;version=1.0.0"]
    assert result.structured_content["csv"].startswith("DATAFLOW,geo")
    serve(monkeypatch, lambda r: httpx.Response(200, text="<?xml version='1.0'?><x/>"))
    result = await call(registry, operazione="dati", dataflow_id="nama_10_gdp", agenzia="istat")
    assert result.is_error and "ISTAT non ha risposto" in text(result)


async def test_ocse_catalogue_may_exceed_the_default_cap(monkeypatch, registry):
    import json

    payload = {"data": {"dataflows": [{"id": "DSD_STES@DF_CLI", "agencyID": "OECD.SDD.STES", "version": "4.1",
                                       "names": {"en": "Composite leading indicators"}}],
                        "pad": "x" * (6 * 1024 * 1024)}}
    serve(monkeypatch, lambda r: httpx.Response(200, content=json.dumps(payload).encode()))
    result = await call(registry, operazione="cerca", testo="leading", agenzia="ocse")
    assert not result.is_error, text(result)
    assert result.structured_content["risultati"][0]["id"] == "OECD.SDD.STES,DSD_STES@DF_CLI"
