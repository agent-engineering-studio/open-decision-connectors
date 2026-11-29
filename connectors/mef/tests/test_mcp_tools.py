"""Lo strumento ``mef``: la libreria è sostituita, niente rete."""

from __future__ import annotations

import zipfile
from contextlib import AsyncExitStack

import httpx
import pytest
from od_connectors_toolkit import ToolRegistry

from opendata_mef import mcp_tools

SRC = "https://www1.finanze.gov.it/finanze3/analisi_stat/v_4_0_0/contenuti/Redditi_2023.zip"
RISULTATO = {"comune": "072021", "anno": "2023", "trovato": True, "numero_contribuenti": 100,
             "reddito_medio_imponibile": 21000.0, "source_url": SRC}


@pytest.fixture
def registry():
    reg = ToolRegistry()
    mcp_tools.register_tools(reg, AsyncExitStack())
    return reg


async def call(registry, **arguments):
    return await registry.call_tool("mef", arguments)


def text(result) -> str:
    return result.content[0].text


def test_registration_metadata(registry):
    (tool,) = registry.list_tools()
    assert tool.name == "mef"
    assert tool.meta == {"source": "mef", "libraries": ["opendata-mef"], "accepts_urls": False,
                         "temi": ["finanza-pubblica"]}
    assert tool.input_schema["properties"]["operazione"]["enum"] == ["redditi"]
    assert set(tool.input_schema["properties"]) == {"operazione", "cod_comune", "anno"}


async def test_mef_redditi_passes_arguments_and_labels_the_source(monkeypatch, registry):
    seen = {}

    async def fetch(cod, **kwargs):
        seen.update(cod=cod, **kwargs)
        return RISULTATO

    monkeypatch.setattr(mcp_tools, "fetch_redditi_comune", fetch)
    result = await call(registry, operazione="redditi", cod_comune="072021", anno=2023)
    assert not result.is_error, text(result)
    assert seen == {"cod": "072021", "anno": 2023}
    data = result.structured_content
    assert data["numero_contribuenti"] == 100
    assert data["source_label"] == "MEF – Dipartimento delle Finanze"
    assert data["source_url"] == SRC and data["measured_at"] is None
    assert "source_label" not in RISULTATO


async def test_mef_year_is_optional(monkeypatch, registry):
    seen = {}

    async def fetch(cod, **kwargs):
        seen.update(kwargs)
        return RISULTATO

    monkeypatch.setattr(mcp_tools, "fetch_redditi_comune", fetch)
    result = await call(registry, operazione="redditi", cod_comune="072021")
    assert not result.is_error and seen == {"anno": None}


async def test_mef_rejects_bad_year(registry):
    result = await call(registry, operazione="redditi", cod_comune="072021", anno=1800)
    assert result.is_error and "«anno»" in text(result) and "l'anno va da 2000 a 2100" in text(result)


@pytest.mark.parametrize("arguments, field", [
    ({"cod_comune": "72021"}, "cod_comune"),
    ({"cod_comune": "072021", "anno": 2101}, "anno"),
    ({"cod_comune": "072021", "anno": True}, "anno"),
    ({"cod_comune": "072021", "anno": "2023"}, "anno"),
])
async def test_mef_rejects_bad_parameters(registry, arguments, field):
    result = await call(registry, operazione="redditi", **arguments)
    assert result.is_error and f"«{field}»" in text(result)


async def test_mef_rejects_unknown_parameter(registry):
    result = await call(registry, operazione="redditi", cod_comune="072021", base_url="http://x.example")
    assert result.is_error and "«base_url» non è previsto" in text(result)


@pytest.mark.parametrize("error", [httpx.ReadTimeout("secret detail"), zipfile.BadZipFile("secret detail"),
                                   ValueError("secret detail")])
async def test_mef_source_failure_is_a_fixed_italian_message(monkeypatch, registry, error):
    async def fetch(cod, **kwargs):
        raise error

    monkeypatch.setattr(mcp_tools, "fetch_redditi_comune", fetch)
    result = await call(registry, operazione="redditi", cod_comune="072021")
    assert result.is_error and text(result) == "Il MEF non ha risposto in modo utilizzabile."


async def test_mef_zip_beyond_the_cap_is_a_fixed_italian_message(monkeypatch, registry):
    from opendata_mef import RedditiTooLarge

    async def fetch(cod, **kwargs):
        raise RedditiTooLarge("secret detail")

    monkeypatch.setattr(mcp_tools, "fetch_redditi_comune", fetch)
    result = await call(registry, operazione="redditi", cod_comune="072021")
    assert result.is_error and text(result) == "I dati del MEF sono troppo grandi per essere letti."
