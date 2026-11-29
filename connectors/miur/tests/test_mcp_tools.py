"""Lo strumento ``miur``: la libreria è sostituita, niente rete."""

from __future__ import annotations

from contextlib import AsyncExitStack

import httpx
import pytest
from od_connectors_toolkit import ToolRegistry

from opendata_miur import mcp_tools

SRC = "https://dati.istruzione.it/opendata/opendata/catalogo/elements1/SCUANAGRAFESTAT20242520240901.csv"
RISULTATO = {"comune": "072021", "trovato": True, "totale_scuole": 12, "source_url": SRC}


@pytest.fixture
def registry():
    reg = ToolRegistry()
    mcp_tools.register_tools(reg, AsyncExitStack())
    return reg


async def call(registry, **arguments):
    return await registry.call_tool("miur", arguments)


def text(result) -> str:
    return result.content[0].text


def test_registration_metadata(registry):
    (tool,) = registry.list_tools()
    assert tool.name == "miur"
    assert tool.meta == {"source": "miur", "libraries": ["opendata-miur"], "accepts_urls": False,
                         "temi": ["servizi"]}
    assert tool.input_schema["properties"]["operazione"]["enum"] == ["scuole"]
    assert set(tool.input_schema["properties"]) == {"operazione", "cod_comune"}


async def test_miur_scuole_passes_arguments_and_labels_the_source(monkeypatch, registry):
    seen = []

    async def fetch(*args, **kwargs):
        seen.append((args, kwargs))
        return RISULTATO

    monkeypatch.setattr(mcp_tools, "fetch_scuole_comune", fetch)
    result = await call(registry, operazione="scuole", cod_comune="072021")
    assert not result.is_error, text(result)
    assert seen == [(("072021",), {})]
    data = result.structured_content
    assert data["totale_scuole"] == 12
    assert data["source_label"] == "Ministero dell'Istruzione – dati della scuola"
    assert data["source_url"] == SRC and data["measured_at"] is None


async def test_miur_not_found_without_url_keeps_the_label(monkeypatch, registry):
    async def fetch(cod, **kwargs):
        return {"comune": cod, "trovato": False, "note": "Codice non mappato."}

    monkeypatch.setattr(mcp_tools, "fetch_scuole_comune", fetch)
    data = (await call(registry, operazione="scuole", cod_comune="072021")).structured_content
    assert data["trovato"] is False and data["source_url"] is None
    assert data["source_label"] == "Ministero dell'Istruzione – dati della scuola"


@pytest.mark.parametrize("value", ["72021", "07202a", "../etc", "072021/x", 72021])
async def test_miur_rejects_bad_cod_comune(registry, value):
    result = await call(registry, operazione="scuole", cod_comune=value)
    assert result.is_error and "«cod_comune»" in text(result)


async def test_miur_rejects_unknown_parameter(registry):
    result = await call(registry, operazione="scuole", cod_comune="072021", base_url="http://x.example")
    assert result.is_error and "«base_url» non è previsto" in text(result)


@pytest.mark.parametrize("error", [httpx.ReadTimeout("secret detail"), ValueError("secret detail")])
async def test_miur_source_failure_is_a_fixed_italian_message(monkeypatch, registry, error):
    async def fetch(cod, **kwargs):
        raise error

    monkeypatch.setattr(mcp_tools, "fetch_scuole_comune", fetch)
    result = await call(registry, operazione="scuole", cod_comune="072021")
    assert result.is_error and text(result) == "Il Ministero dell'Istruzione non ha risposto in modo utilizzabile."
