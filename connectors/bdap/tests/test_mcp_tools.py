"""Lo strumento ``bdap``: la libreria è sostituita, niente rete."""

from __future__ import annotations

from contextlib import AsyncExitStack

import httpx
import pytest
from od_connectors_toolkit import ToolRegistry

from opendata_bdap import BdapError, mcp_tools

PAGE = "https://bdap-opendata.rgs.mef.gov.it/tema/151_bilanci-degli-enti-della-pubblica-amministrazione"
BILANCIO = {
    "comune": "072021", "denominazione": "GIOIA DEL COLLE", "anno": 2024, "trovato": True,
    "entrate": [{"codice_titolo": "1", "descrizione": "Tributarie", "importo_cumulato": 10.0,
                 "mese_riferimento": "2024-12"}],
    "totale_entrate": 10.0, "spese": [], "totale_spese": 0.0, "source_url": PAGE,
    "sources": [{"url": PAGE, "estratto_il": "2026-11-28", "licenza": "CC BY"}],
}


@pytest.fixture
def registry():
    reg = ToolRegistry()
    mcp_tools.register_tools(reg, AsyncExitStack())
    return reg


async def call(registry, **arguments):
    return await registry.call_tool("bdap", arguments)


def text(result) -> str:
    return result.content[0].text


def test_registration_metadata(registry):
    (tool,) = registry.list_tools()
    assert tool.name == "bdap"
    assert tool.meta == {"source": "bdap", "libraries": ["opendata-bdap"], "accepts_urls": False,
                         "temi": ["finanza-pubblica"]}
    assert tool.input_schema["properties"]["operazione"]["enum"] == ["bilancio"]
    assert set(tool.input_schema["properties"]) == {"operazione", "cod_comune", "anno"}


async def test_bdap_bilancio_passes_arguments_and_labels_the_source(monkeypatch, registry):
    seen = {}

    async def fetch(cod, *, anno=None, base_url=None):
        seen.update(cod=cod, anno=anno, base_url=base_url)
        return BILANCIO

    monkeypatch.setattr(mcp_tools, "fetch_bilancio_comune", fetch)
    result = await call(registry, operazione="bilancio", cod_comune="072021", anno=2024)
    assert not result.is_error, text(result)
    assert seen == {"cod": "072021", "anno": 2024, "base_url": None}
    data = result.structured_content
    assert data["totale_entrate"] == 10.0 and data["anno"] == 2024
    assert data["source_label"] == "BDAP – Ragioneria Generale dello Stato"
    assert data["source_url"] == PAGE and data["measured_at"] is None
    assert "_result_cache" not in data and "source_label" not in BILANCIO  # la cache non viene toccata


async def test_bdap_not_found_still_cites_the_source(monkeypatch, registry):
    async def fetch(cod, *, anno=None, base_url=None):
        return {"comune": cod, "trovato": False, "note": "Nessun dato BDAP/SIOPE trovato per gli anni recenti."}

    monkeypatch.setattr(mcp_tools, "fetch_bilancio_comune", fetch)
    result = await call(registry, operazione="bilancio", cod_comune="072021")
    data = result.structured_content
    assert data["trovato"] is False and data["source_url"] == PAGE


@pytest.mark.parametrize("arguments, field", [
    ({"cod_comune": "72021"}, "cod_comune"),
    ({"cod_comune": "07202a"}, "cod_comune"),
    ({"cod_comune": "072021", "anno": 1999}, "anno"),
    ({"cod_comune": "072021", "anno": 2101}, "anno"),
    ({"cod_comune": "072021", "anno": True}, "anno"),
    ({"cod_comune": "072021", "anno": "2024"}, "anno"),
])
async def test_bdap_rejects_bad_parameters(registry, arguments, field):
    result = await call(registry, operazione="bilancio", **arguments)
    assert result.is_error and f"«{field}»" in text(result)


async def test_bdap_requires_cod_comune(registry):
    result = await call(registry, operazione="bilancio")
    assert result.is_error and text(result) == (
        "Parametri non validi per l'operazione «bilancio»: manca «cod_comune».")


async def test_bdap_rejects_unknown_parameter(registry):
    result = await call(registry, operazione="bilancio", cod_comune="072021", url="http://x.example")
    assert result.is_error and "«url» non è previsto" in text(result)


@pytest.mark.parametrize("error", [BdapError("secret detail"), httpx.ReadTimeout("secret detail")])
async def test_bdap_source_failure_is_a_fixed_italian_message(monkeypatch, registry, error):
    async def fetch(cod, *, anno=None, base_url=None):
        raise error

    monkeypatch.setattr(mcp_tools, "fetch_bilancio_comune", fetch)
    result = await call(registry, operazione="bilancio", cod_comune="072021")
    assert result.is_error and text(result) == "La BDAP non ha risposto in modo utilizzabile."
