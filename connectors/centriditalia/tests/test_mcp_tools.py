"""Lo strumento ``centriditalia``: il client è sostituito, niente rete e niente mirror."""

from __future__ import annotations

from contextlib import AsyncExitStack

import pytest
from od_connectors_toolkit import ToolRegistry

from opendata_centriditalia import CentriDItaliaClient, CentriDItaliaError, mcp_tools

CSV = "https://centriditalia.s3.example/centri.csv"
ROW = {"centro_id": "189440", "centro_denominazione": "BASILIADE", "capienza": 60, "presenze_giornaliere": 40}


def envelope(results=None, **extra):
    return {"results": results if results is not None else [ROW], "count": 1, "source_url": CSV,
            "licenza": "CC-BY 4.0", "refreshed_at": "1764000000.0", **extra}


@pytest.fixture
def registry():
    reg = ToolRegistry()
    mcp_tools.register_tools(reg, AsyncExitStack())
    return reg


async def call(registry, **arguments):
    return await registry.call_tool("centriditalia", arguments)


def text(result) -> str:
    return result.content[0].text


def test_registration_metadata(registry):
    (tool,) = registry.list_tools()
    assert tool.name == "centriditalia"
    assert tool.meta == {"source": "centriditalia", "libraries": ["opendata-centriditalia"],
                         "accepts_urls": False, "temi": ["popolazione"]}
    assert tool.input_schema["properties"]["operazione"]["enum"] == ["cerca", "dettaglio", "accoglienza"]


@pytest.mark.parametrize("codice, livello, argomento", [
    ("072006", "comune", "comune_codice_istat"),
    ("072", "provincia", "provincia_cm_codice_istat"),
    ("16", "regione", "regione_codice_istat"),
])
async def test_centriditalia_codice_picks_the_level(monkeypatch, registry, codice, livello, argomento):
    seen = {}

    async def search_centri(self, **kwargs):
        seen.update(kwargs)
        return envelope(has_more=True)

    monkeypatch.setattr(CentriDItaliaClient, "search_centri", search_centri)
    result = await call(registry, operazione="cerca", codice_istat=codice, limit=7)
    assert not result.is_error, text(result)
    assert seen == {argomento: codice, "limit": 7}
    data = result.structured_content
    assert data["livello"] == livello and data["ha_altri"] is True
    assert data["risultati"] == [ROW] and data["conteggio"] == 1
    assert data["source_label"] == "Centri d'Italia (openpolis)"
    assert data["source_url"] == CSV and data["measured_at"] is None
    assert data["licenza"] == "CC-BY 4.0"


async def test_centriditalia_cerca_default_limit(monkeypatch, registry):
    seen = {}

    async def search_centri(self, **kwargs):
        seen.update(kwargs)
        return envelope()

    monkeypatch.setattr(CentriDItaliaClient, "search_centri", search_centri)
    await call(registry, operazione="cerca", codice_istat="072006")
    assert seen["limit"] == 20


async def test_centriditalia_dettaglio(monkeypatch, registry):
    async def get_centro(self, centro_id):
        assert centro_id == "189440"
        return envelope(centro_id=centro_id)

    monkeypatch.setattr(CentriDItaliaClient, "get_centro", get_centro)
    result = await call(registry, operazione="dettaglio", centro_id=189440)
    assert not result.is_error, text(result)
    data = result.structured_content
    assert data["osservazioni"] == [ROW] and data["centro_id"] == "189440"
    assert data["source_label"] == "Centri d'Italia (openpolis)" and data["source_url"] == CSV


async def test_centriditalia_dettaglio_unknown_centre(monkeypatch, registry):
    async def get_centro(self, centro_id):
        return envelope(results=[])

    monkeypatch.setattr(CentriDItaliaClient, "get_centro", get_centro)
    result = await call(registry, operazione="dettaglio", centro_id="999")
    assert result.is_error and text(result).startswith("Centro non trovato")


async def test_centriditalia_accoglienza(monkeypatch, registry):
    seen = {}

    async def territorio_aggregate(self, **kwargs):
        seen.update(kwargs)
        return envelope(results=[], aggregato={"centri": 3, "capienza_totale": 120})

    monkeypatch.setattr(CentriDItaliaClient, "territorio_aggregate", territorio_aggregate)
    result = await call(registry, operazione="accoglienza", codice_istat="072")
    assert not result.is_error, text(result)
    assert seen == {"provincia_cm_codice_istat": "072"}
    data = result.structured_content
    assert data["aggregato"] == {"centri": 3, "capienza_totale": 120} and data["livello"] == "provincia"
    assert data["source_label"] == "Centri d'Italia (openpolis)" and data["measured_at"] is None


@pytest.mark.parametrize("arguments, field", [
    ({"operazione": "cerca", "codice_istat": "7"}, "codice_istat"),
    ({"operazione": "cerca", "codice_istat": "072006", "limit": 51}, "limit"),
    ({"operazione": "cerca", "codice_istat": "072006", "limit": True}, "limit"),
    ({"operazione": "dettaglio", "centro_id": "a b"}, "centro_id"),
    ({"operazione": "dettaglio", "centro_id": "'; DROP"}, "centro_id"),
    ({"operazione": "accoglienza", "codice_istat": "abcdef"}, "codice_istat"),
])
async def test_centriditalia_rejects_bad_parameters(registry, arguments, field):
    result = await call(registry, **arguments)
    assert result.is_error and f"«{field}»" in text(result)


async def test_centriditalia_source_failure_is_fixed(monkeypatch, registry):
    async def search_centri(self, **kwargs):
        raise CentriDItaliaError("HTTP 500 scaricando https://secret.example/x.csv")

    monkeypatch.setattr(CentriDItaliaClient, "search_centri", search_centri)
    result = await call(registry, operazione="cerca", codice_istat="072006")
    assert result.is_error and text(result) == "Centri d'Italia non ha risposto in modo utilizzabile."
