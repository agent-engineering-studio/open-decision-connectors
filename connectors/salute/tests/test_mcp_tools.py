"""Lo strumento ``salute``: la libreria è sostituita, niente rete."""

from __future__ import annotations

from contextlib import AsyncExitStack

import httpx
import pytest
from od_connectors_toolkit import ToolRegistry

from opendata_salute import mcp_tools

PAGE = "https://www.dati.salute.gov.it/dati/dettaglioDataset.jsp?menu=dati&idPag=5"
RISULTATO = {"comune": "072021", "trovato": True, "totale_farmacie": 4, "source_url": PAGE}


@pytest.fixture
def registry():
    reg = ToolRegistry()
    mcp_tools.register_tools(reg, AsyncExitStack())
    return reg


async def call(registry, **arguments):
    return await registry.call_tool("salute", arguments)


def text(result) -> str:
    return result.content[0].text


def test_registration_metadata(registry):
    (tool,) = registry.list_tools()
    assert tool.name == "salute"
    assert tool.meta == {"source": "salute", "libraries": ["opendata-salute"], "accepts_urls": False,
                         "temi": ["servizi"]}
    assert tool.input_schema["properties"]["operazione"]["enum"] == ["farmacie"]
    assert set(tool.input_schema["properties"]) == {"operazione", "cod_comune"}


async def test_salute_farmacie_passes_arguments_and_labels_the_source(monkeypatch, registry):
    seen = []

    async def fetch(*args, **kwargs):
        seen.append((args, kwargs))
        return RISULTATO

    monkeypatch.setattr(mcp_tools, "fetch_farmacie_comune", fetch)
    result = await call(registry, operazione="farmacie", cod_comune="072021")
    assert not result.is_error, text(result)
    assert seen == [(("072021",), {})]
    data = result.structured_content
    assert data["totale_farmacie"] == 4
    assert data["source_label"] == "Ministero della Salute (NSIS)"
    assert data["source_url"] == PAGE and data["measured_at"] is None


@pytest.mark.parametrize("value", ["72021", "07202a", "../etc", "072021?x=1", None])
async def test_salute_rejects_bad_cod_comune(registry, value):
    result = await call(registry, operazione="farmacie", cod_comune=value)
    assert result.is_error and "«cod_comune»" in text(result)


async def test_salute_rejects_unknown_parameter(registry):
    result = await call(registry, operazione="farmacie", cod_comune="072021", url="http://x.example")
    assert result.is_error and "«url» non è previsto" in text(result)


@pytest.mark.parametrize("error", [httpx.ReadTimeout("secret detail"), ValueError("secret detail")])
async def test_salute_source_failure_is_a_fixed_italian_message(monkeypatch, registry, error):
    async def fetch(cod, **kwargs):
        raise error

    monkeypatch.setattr(mcp_tools, "fetch_farmacie_comune", fetch)
    result = await call(registry, operazione="farmacie", cod_comune="072021")
    assert result.is_error and text(result) == "Il Ministero della Salute non ha risposto in modo utilizzabile."
