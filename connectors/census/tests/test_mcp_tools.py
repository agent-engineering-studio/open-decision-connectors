"""Lo strumento ``census``: la libreria è sostituita, niente rete."""

from __future__ import annotations

from contextlib import AsyncExitStack

import httpx
import pytest
from od_connectors_toolkit import ToolRegistry

from opendata_census import mcp_tools

SRC = "https://ottomilacensus.istat.it/fileadmin/download/16/confini/confini_16.csv"
RISULTATO = {"comune": "072021", "anno": 2011, "trovato": True, "source_url": SRC, "sources": [{"url": SRC}]}


@pytest.fixture
def registry():
    reg = ToolRegistry()
    mcp_tools.register_tools(reg, AsyncExitStack())
    return reg


async def call(registry, **arguments):
    return await registry.call_tool("census", arguments)


def text(result) -> str:
    return result.content[0].text


def test_registration_metadata(registry):
    (tool,) = registry.list_tools()
    assert tool.name == "census"
    assert tool.meta == {"source": "census", "libraries": ["opendata-census"], "accepts_urls": False,
                         "temi": ["popolazione"]}
    assert tool.input_schema["properties"]["operazione"]["enum"] == ["indicatori"]
    assert set(tool.input_schema["properties"]) == {"operazione", "cod_comune", "tema"}


@pytest.mark.parametrize("tema, funzione", [
    ("casa", "fetch_casa_comune"), ("istruzione", "fetch_grado_istruzione_comune"),
    ("lavoro", "fetch_lavoro_comune"), ("welfare", "fetch_welfare_comune"),
])
async def test_census_tema_dispatches(monkeypatch, registry, tema, funzione):
    calls = []

    def make(name):
        async def fetch(*args, **kwargs):
            calls.append((name, args, kwargs))
            return RISULTATO
        return fetch

    for name in ("fetch_casa_comune", "fetch_grado_istruzione_comune", "fetch_lavoro_comune",
                 "fetch_welfare_comune"):
        monkeypatch.setattr(mcp_tools, name, make(name))
    result = await call(registry, operazione="indicatori", cod_comune="072021", tema=tema)
    assert not result.is_error, text(result)
    assert calls == [(funzione, ("072021",), {})]  # nessun base_url: lo sceglie l'operatore
    data = result.structured_content
    assert data["anno"] == 2011 and data["source_url"] == SRC and data["measured_at"] is None
    assert data["source_label"] == "8milaCensus (ISTAT), censimento 2011"


async def test_census_not_found_still_cites_the_source(monkeypatch, registry):
    async def fetch(cod, **kwargs):
        return {"comune": cod, "trovato": False, "note": "Comune assente."}

    monkeypatch.setattr(mcp_tools, "fetch_casa_comune", fetch)
    result = await call(registry, operazione="indicatori", cod_comune="072021", tema="casa")
    data = result.structured_content
    assert data["trovato"] is False and data["source_label"] == "8milaCensus (ISTAT), censimento 2011"
    assert data["source_url"] is None


@pytest.mark.parametrize("arguments, field", [
    ({"cod_comune": "72021", "tema": "casa"}, "cod_comune"),
    ({"cod_comune": "../../x", "tema": "casa"}, "cod_comune"),
    ({"cod_comune": "072021", "tema": "reddito"}, "tema"),
    ({"cod_comune": "072021", "tema": 3}, "tema"),
])
async def test_census_rejects_bad_parameters(monkeypatch, registry, arguments, field):
    async def fetch(*a, **k):
        raise AssertionError("la libreria non va chiamata")

    monkeypatch.setattr(mcp_tools, "fetch_casa_comune", fetch)
    result = await call(registry, operazione="indicatori", **arguments)
    assert result.is_error and f"«{field}»" in text(result)


async def test_census_requires_tema(registry):
    result = await call(registry, operazione="indicatori", cod_comune="072021")
    assert result.is_error and text(result) == (
        "Parametri non validi per l'operazione «indicatori»: manca «tema».")


async def test_census_rejects_unknown_parameter(registry):
    result = await call(registry, operazione="indicatori", cod_comune="072021", tema="casa",
                        base_url="http://x.example")
    assert result.is_error and "«base_url» non è previsto" in text(result)


@pytest.mark.parametrize("error", [httpx.ReadTimeout("secret detail"), ValueError("secret detail")])
async def test_census_source_failure_is_a_fixed_italian_message(monkeypatch, registry, error):
    async def fetch(cod, **kwargs):
        raise error

    monkeypatch.setattr(mcp_tools, "fetch_lavoro_comune", fetch)
    result = await call(registry, operazione="indicatori", cod_comune="072021", tema="lavoro")
    assert result.is_error and text(result) == "8milaCensus non ha risposto in modo utilizzabile."
