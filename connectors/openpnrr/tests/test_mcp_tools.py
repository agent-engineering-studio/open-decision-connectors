"""Lo strumento ``openpnrr``: il client è sostituito, niente rete."""

from __future__ import annotations

from contextlib import AsyncExitStack

import pytest
from od_connectors_toolkit import ToolRegistry

from opendata_openpnrr import OpenPnrrClient, OpenPnrrError, Territorio, mcp_tools

BARI = Territorio(id=7, slug="bari", denominazione="Bari", istat_id="072006", tipologia="C")
LIST_URL = "https://openpnrr.it/api/v1/progetti?page=1&page_size=20&territori=7"


@pytest.fixture
def registry():
    reg = ToolRegistry()
    mcp_tools.register_tools(reg, AsyncExitStack())
    return reg


async def call(registry, **arguments):
    return await registry.call_tool("openpnrr", arguments)


def text(result) -> str:
    return result.content[0].text


def test_registration_metadata(registry):
    (tool,) = registry.list_tools()
    assert tool.name == "openpnrr"
    assert tool.meta == {"source": "openpnrr", "libraries": ["opendata-openpnrr"], "accepts_urls": False,
                         "temi": ["investimenti"]}
    assert tool.input_schema["properties"]["operazione"]["enum"] == ["cerca", "dettaglio"]


async def test_openpnrr_cerca_resolves_then_searches(monkeypatch, registry):
    seen = {}

    async def resolve_territorio(self, **kwargs):
        seen["resolve"] = kwargs
        return BARI

    async def search_progetti(self, **kwargs):
        seen["search"] = kwargs
        return {"total": 1, "has_more": False, "next_offset": None, "results": [{"id": 5, "titolo": "Scuola"}],
                "source_url": LIST_URL, "licenza": "ODbL 1.0"}

    monkeypatch.setattr(OpenPnrrClient, "resolve_territorio", resolve_territorio)
    monkeypatch.setattr(OpenPnrrClient, "search_progetti", search_progetti)
    result = await call(registry, operazione="cerca", codice_istat="072006", testo="scuola", limit=5)
    assert not result.is_error, text(result)
    assert seen["resolve"] == {"istat_id": "072006"}
    assert seen["search"] == {"territori": 7, "descrizione": "scuola", "limit": 5}
    data = result.structured_content
    assert data["progetti"] == [{"id": 5, "titolo": "Scuola"}] and data["totale"] == 1
    assert data["territorio"]["denominazione"] == "Bari"
    assert data["source_label"] == "OpenPNRR (openpolis)" and data["source_url"] == LIST_URL
    assert data["measured_at"] is None and data["licenza"] == "ODbL 1.0"


async def test_openpnrr_unresolved_territory(monkeypatch, registry):
    async def resolve_territorio(self, **kwargs):
        return None

    async def search_progetti(self, **kwargs):
        raise AssertionError("senza territorio non si cerca")

    monkeypatch.setattr(OpenPnrrClient, "resolve_territorio", resolve_territorio)
    monkeypatch.setattr(OpenPnrrClient, "search_progetti", search_progetti)
    result = await call(registry, operazione="cerca", codice_istat="072999")
    assert not result.is_error, text(result)
    data = result.structured_content
    assert data["progetti"] == [] and data["nota"] == "Territorio non trovato in OpenPNRR."
    assert data["source_label"] == "OpenPNRR (openpolis)" and data["source_url"].startswith("https://openpnrr.it")
    assert data["measured_at"] is None


async def test_openpnrr_dettaglio(monkeypatch, registry):
    seen = []

    async def get_progetto(self, progetto_id):
        seen.append(progetto_id)
        return {"id": 184335, "titolo": "Scuola", "pagamenti_totale": 10.0,
                "source_url": "https://openpnrr.it/api/v1/progetti/184335", "licenza": "ODbL 1.0"}

    monkeypatch.setattr(OpenPnrrClient, "get_progetto", get_progetto)
    result = await call(registry, operazione="dettaglio", progetto_id=184335)
    assert not result.is_error, text(result)
    assert seen == ["184335"]
    data = result.structured_content
    assert data["progetto"]["pagamenti_totale"] == 10.0
    assert data["source_url"] == "https://openpnrr.it/api/v1/progetti/184335" and data["measured_at"] is None


async def test_openpnrr_dettaglio_not_found(monkeypatch, registry):
    async def get_progetto(self, progetto_id):
        raise OpenPnrrError("Not found: https://secret.example/x")

    monkeypatch.setattr(OpenPnrrClient, "get_progetto", get_progetto)
    result = await call(registry, operazione="dettaglio", progetto_id="1")
    assert result.is_error and text(result) == "Progetto non trovato: controlla l'id con l'operazione «cerca»."


@pytest.mark.parametrize("arguments, field", [
    ({"operazione": "cerca", "codice_istat": "12345"}, "codice_istat"),
    ({"operazione": "cerca", "codice_istat": "072006", "limit": 51}, "limit"),
    ({"operazione": "cerca", "codice_istat": "072006", "testo": ""}, "testo"),
    ({"operazione": "dettaglio", "progetto_id": "12/../3"}, "progetto_id"),
    ({"operazione": "dettaglio", "progetto_id": "abc"}, "progetto_id"),
    ({"operazione": "dettaglio", "progetto_id": True}, "progetto_id"),
])
async def test_openpnrr_rejects_bad_parameters(registry, arguments, field):
    result = await call(registry, **arguments)
    assert result.is_error and f"«{field}»" in text(result)


async def test_openpnrr_source_failure_is_fixed(monkeypatch, registry):
    async def resolve_territorio(self, **kwargs):
        raise OpenPnrrError("HTTP 500 secret")

    monkeypatch.setattr(OpenPnrrClient, "resolve_territorio", resolve_territorio)
    result = await call(registry, operazione="cerca", codice_istat="072006")
    assert result.is_error and text(result) == "OpenPNRR non ha risposto in modo utilizzabile."
