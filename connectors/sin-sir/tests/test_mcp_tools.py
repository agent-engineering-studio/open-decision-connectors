"""Lo strumento ``sinsir``: il client è sostituito, niente rete."""

from __future__ import annotations

from contextlib import AsyncExitStack

import pytest
from od_connectors_toolkit import ToolRegistry

from opendata_sin_sir import ContaminationInfo, SinSirClient, mcp_tools


@pytest.fixture
def registry():
    reg = ToolRegistry()
    mcp_tools.register_tools(reg, AsyncExitStack())
    return reg


@pytest.fixture(autouse=True)
def _fresh_cache():
    SinSirClient._cache.clear()
    yield
    SinSirClient._cache.clear()


async def call(registry, **arguments):
    return await registry.call_tool("sinsir", arguments)


def text(result) -> str:
    return result.content[0].text


def test_registration_metadata(registry):
    (tool,) = registry.list_tools()
    assert tool.name == "sinsir"
    assert tool.meta == {"source": "sinsir", "libraries": ["opendata-sin-sir"], "accepts_urls": False,
                         "temi": ["ambiente"]}
    assert tool.input_schema["properties"]["operazione"]["enum"] == ["contaminazione", "procedimenti"]


INFO = ContaminationInfo(contaminato=True, sin=True, sin_denominazione="Taranto", sir_procedimenti=25,
                         sir_contaminati=9, matrici=["SSAS"], source_url="https://x.it/FeatureServer/1",
                         licenza="ISPRA MOSAICO — siti contaminati (CC BY-SA 3.0 IT)")


async def test_contaminazione(monkeypatch, registry):
    seen = {}

    async def contamination_at(self, lat, lon, cod_comune):
        seen.update(lat=lat, lon=lon, cod_comune=cod_comune)
        return INFO

    monkeypatch.setattr(SinSirClient, "contamination_at", contamination_at)
    result = await call(registry, operazione="contaminazione", lat=40.49, lon=17.24, cod_comune="073027")
    assert not result.is_error, text(result)
    assert seen == {"lat": 40.49, "lon": 17.24, "cod_comune": "073027"}
    data = result.structured_content
    assert data["interrogabile"] is True and data["contaminato"] is True and data["sin"] is True
    assert data["sir_procedimenti"] == 25 and data["matrici"] == ["SSAS"]
    assert data["source_label"] == "ISPRA MOSAICO"
    assert data["source_url"].startswith("https://sinacloud.isprambiente.it/") and data["measured_at"] is None


async def test_contaminazione_not_queryable(monkeypatch, registry):
    async def contamination_at(self, lat, lon, cod_comune):
        return None

    monkeypatch.setattr(SinSirClient, "contamination_at", contamination_at)
    data = (await call(registry, operazione="contaminazione", lat=40.49, lon=17.24,
                       cod_comune="073027")).structured_content
    assert data["interrogabile"] is False and "contaminato" not in data
    assert data["source_label"] == "ISPRA MOSAICO"


@pytest.mark.parametrize("lat, lon", [(91, 10), (-91, 10), (41, 181), (41, -181)])
async def test_coordinates_are_checked(monkeypatch, registry, lat, lon):
    async def contamination_at(self, *a):  # pragma: no cover
        raise AssertionError("la fonte non va chiamata")

    monkeypatch.setattr(SinSirClient, "contamination_at", contamination_at)
    result = await call(registry, operazione="contaminazione", lat=lat, lon=lon, cod_comune="073027")
    assert result.is_error and text(result).startswith("Parametri non validi per l'operazione «contaminazione»: ")


async def test_procedimenti(httpx_mock, registry):
    httpx_mock.add_response(json={"count": 25})
    httpx_mock.add_response(json={"count": 9})
    result = await call(registry, operazione="procedimenti", cod_comune="073027")
    assert not result.is_error, text(result)
    data = result.structured_content
    assert data["totale"] == 25 and data["contaminati"] == 9
    assert data["source_label"] == "ISPRA MOSAICO" and data["measured_at"] is None


async def test_procedimenti_source_failure_is_italian(httpx_mock, registry):
    httpx_mock.add_response(status_code=503, text="SEGRETO-INTERNO")
    result = await call(registry, operazione="procedimenti", cod_comune="073027")
    assert result.is_error and text(result) == mcp_tools.E_SOURCE


@pytest.mark.parametrize("cod", ["73027", "07302a", "073027' OR 1=1", ""])
async def test_procedimenti_bad_cod_comune(httpx_mock, registry, cod):
    result = await call(registry, operazione="procedimenti", cod_comune=cod)
    assert result.is_error and "serve il codice ISTAT del comune (6 cifre)" in text(result)
    assert not httpx_mock.get_requests()
