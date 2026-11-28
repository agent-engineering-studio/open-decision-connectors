"""Lo strumento ``opencoesione``: il client è sostituito, niente rete."""

from __future__ import annotations

from contextlib import AsyncExitStack

import pytest
from od_connectors_toolkit import ToolRegistry

from opendata_opencoesione import OpenCoesioneClient, OpenCoesioneError, mcp_tools

API = "https://opencoesione.gov.it/it/api/progetti.json?page=1&page_size=20&territorio=bari-comune"


@pytest.fixture
def registry():
    reg = ToolRegistry()
    mcp_tools.register_tools(reg, AsyncExitStack())
    return reg


async def call(registry, **arguments):
    return await registry.call_tool("opencoesione", arguments)


def text(result) -> str:
    return result.content[0].text


def test_registration_metadata(registry):
    (tool,) = registry.list_tools()
    assert tool.name == "opencoesione"
    assert tool.meta == {"source": "opencoesione", "libraries": ["opendata-opencoesione"],
                         "accepts_urls": False, "temi": ["investimenti"]}
    assert tool.input_schema["properties"]["operazione"]["enum"] == ["cerca", "dettaglio", "totali"]


@pytest.mark.parametrize("codice, argomento", [
    ("072006", "cod_comune"), ("072", "cod_provincia"), ("16", "cod_regione"),
])
async def test_opencoesione_cerca_picks_the_level(monkeypatch, registry, codice, argomento):
    seen = {}

    async def search_projects(self, **kwargs):
        seen.update(kwargs)
        return {"total": 1, "has_more": False, "next_offset": None, "results": [{"clp": "4MTRA111102"}],
                "facets": {"x": 1}, "source_url": API, "licenza": "CC BY-SA 3.0"}

    monkeypatch.setattr(OpenCoesioneClient, "search_projects", search_projects)
    result = await call(registry, operazione="cerca", codice_istat=codice, tema="energia", limit=5)
    assert not result.is_error, text(result)
    assert seen == {argomento: codice, "tema": "energia", "limit": 5}
    data = result.structured_content
    assert data["totale"] == 1 and data["risultati"] == [{"clp": "4MTRA111102"}]
    assert data["source_label"] == "OpenCoesione" and data["source_url"] == API
    assert data["measured_at"] is None and data["licenza"] == "CC BY-SA 3.0"


async def test_opencoesione_unknown_tema(monkeypatch, registry):
    async def search_projects(self, **kwargs):
        raise ValueError("Tema 'xx' non valido. Valori ammessi: energia, ambiente")

    monkeypatch.setattr(OpenCoesioneClient, "search_projects", search_projects)
    result = await call(registry, operazione="cerca", codice_istat="072006", tema="gelati")
    assert result.is_error
    assert text(result) == "Tema non riconosciuto da OpenCoesione: «gelati»."


async def test_opencoesione_unknown_tema_with_the_real_library(registry, httpx_mock):
    httpx_mock.add_response(json={"results": [{"slug": "bari-comune", "denominazione": "Bari", "cod_reg": 16, "cod_prov": 72,
                                               "tipo": "C", "cod_com": 72006}]})
    result = await call(registry, operazione="cerca", codice_istat="072006", tema="gelati")
    assert result.is_error and text(result) == "Tema non riconosciuto da OpenCoesione: «gelati»."


async def test_opencoesione_territory_not_found(monkeypatch, registry):
    async def search_projects(self, **kwargs):
        raise OpenCoesioneError("Nessun territorio OpenCoesione per il codice ISTAT '072999'")

    monkeypatch.setattr(OpenCoesioneClient, "search_projects", search_projects)
    result = await call(registry, operazione="cerca", codice_istat="072999")
    assert result.is_error and text(result) == "Territorio non trovato in OpenCoesione."


async def test_opencoesione_dettaglio(monkeypatch, registry):
    seen = []

    async def get_project(self, clp):
        seen.append(clp)
        return {"cod_locale_progetto": "4MTRA111102", "oc_titolo_progetto": "Strada",
                "source_url": "https://opencoesione.gov.it/it/api/progetti/4mtra111102.json",
                "licenza": "CC BY-SA 3.0"}

    monkeypatch.setattr(OpenCoesioneClient, "get_project", get_project)
    result = await call(registry, operazione="dettaglio", clp="4MTRA111102")
    assert not result.is_error, text(result)
    assert seen == ["4MTRA111102"]
    data = result.structured_content
    assert data["progetto"]["oc_titolo_progetto"] == "Strada"
    assert data["source_label"] == "OpenCoesione"
    assert data["source_url"] == "https://opencoesione.gov.it/it/progetti/4mtra111102/"
    assert data["measured_at"] is None


async def test_opencoesione_dettaglio_not_found(monkeypatch, registry):
    async def get_project(self, clp):
        raise OpenCoesioneError("Not found: https://x.example/secret")

    monkeypatch.setattr(OpenCoesioneClient, "get_project", get_project)
    result = await call(registry, operazione="dettaglio", clp="ZZZ")
    assert result.is_error and text(result) == "Progetto non trovato: controlla il CLP con l'operazione «cerca»."


@pytest.mark.parametrize("codice, argomento", [("072006", "cod_comune"), ("16", "cod_regione")])
async def test_opencoesione_totali(monkeypatch, registry, codice, argomento):
    seen = {}

    async def territorial_aggregates(self, **kwargs):
        seen.update(kwargs)
        return {"contesto": {"popolazione": 316000}, "aggregati": {"totali": {"costo_pubblico": "10"}},
                "data_aggiornamento": "20260630", "source_url": "https://opencoesione.gov.it/it/api/aggregati/x.json",
                "licenza": "CC BY-SA 3.0"}

    monkeypatch.setattr(OpenCoesioneClient, "territorial_aggregates", territorial_aggregates)
    result = await call(registry, operazione="totali", codice_istat=codice)
    assert not result.is_error, text(result)
    assert seen == {argomento: codice}
    data = result.structured_content
    assert data["aggregati"] == {"totali": {"costo_pubblico": "10"}} and data["contesto"] == {"popolazione": 316000}
    assert data["source_label"] == "OpenCoesione" and data["measured_at"] is None


@pytest.mark.parametrize("arguments, field", [
    ({"operazione": "cerca", "codice_istat": "7"}, "codice_istat"),
    ({"operazione": "cerca", "codice_istat": "072006", "limit": 0}, "limit"),
    ({"operazione": "cerca", "codice_istat": "072006", "tema": "x" * 80}, "tema"),
    ({"operazione": "dettaglio", "clp": "../../etc"}, "clp"),
    ({"operazione": "dettaglio", "clp": "a/b"}, "clp"),
    ({"operazione": "totali", "codice_istat": "xx"}, "codice_istat"),
])
async def test_opencoesione_rejects_bad_parameters(registry, arguments, field):
    result = await call(registry, **arguments)
    assert result.is_error and f"«{field}»" in text(result)


async def test_opencoesione_source_failure_is_fixed(monkeypatch, registry):
    async def territorial_aggregates(self, **kwargs):
        raise OpenCoesioneError("HTTP 500 on GET secret")

    monkeypatch.setattr(OpenCoesioneClient, "territorial_aggregates", territorial_aggregates)
    result = await call(registry, operazione="totali", codice_istat="072006")
    assert result.is_error and text(result) == "OpenCoesione non ha risposto in modo utilizzabile."
