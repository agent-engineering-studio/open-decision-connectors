"""Lo strumento ``landscape``: gli adattatori sono sostituiti, niente rete."""

from __future__ import annotations

from contextlib import AsyncExitStack

import pytest
from od_connectors_toolkit import ToolRegistry

import opendata_landscape
from opendata_landscape import LandscapeConstraint, mcp_tools


@pytest.fixture
def registry():
    reg = ToolRegistry()
    mcp_tools.register_tools(reg, AsyncExitStack())
    return reg


async def call(registry, **arguments):
    return await registry.call_tool("landscape", arguments)


def text(result) -> str:
    return result.content[0].text


def test_registration_metadata(registry):
    (tool,) = registry.list_tools()
    assert tool.name == "landscape"
    assert tool.meta == {"source": "landscape", "libraries": ["opendata-landscape"], "accepts_urls": False,
                         "temi": ["territorio"]}
    assert tool.input_schema["properties"]["operazione"]["enum"] == ["stato", "vincolo"]


async def test_stato_covered_region(registry):
    result = await call(registry, operazione="stato", regione="Regione Puglia")
    assert not result.is_error, text(result)
    data = result.structured_content
    assert data["queryable"] is True and data["provider"] == "puglia"
    assert data["service_url"].startswith("https://")
    assert data["source_label"] == "Regione Puglia – piano paesaggistico"
    assert data["source_url"] == data["service_url"] and data["measured_at"] is None


async def test_stato_uncovered_region(registry):
    data = (await call(registry, operazione="stato", regione="Molise")).structured_content
    assert data["queryable"] is False and data["service_url"] is None
    assert data["source_label"] == "Regione Molise – piano paesaggistico" and data["source_url"] is None


async def test_stato_label_is_bounded(registry):
    data = (await call(registry, operazione="stato", regione="x" * 400)).structured_content
    assert len(data["source_label"]) < 130


async def test_vincolo_found(monkeypatch, registry):
    seen = {}

    async def constraint_at(*, lat, lon, cod_comune, provider=None):
        seen.update(lat=lat, lon=lon, cod_comune=cod_comune, provider=provider)
        return LandscapeConstraint(vincolato=True, tutele=["Territori costieri"], regione="Puglia",
                                   source_url="https://sit.puglia.it/identify?x=1", licenza="Regione Puglia — PPTR")

    monkeypatch.setattr(opendata_landscape, "constraint_at", constraint_at)
    result = await call(registry, operazione="vincolo", lat=40.5, lon=17.2, cod_comune="073027")
    assert not result.is_error, text(result)
    assert seen == {"lat": 40.5, "lon": 17.2, "cod_comune": "073027", "provider": None}
    data = result.structured_content
    assert data["coperto"] is True and data["vincolato"] is True and data["tutele"] == ["Territori costieri"]
    assert data["source_label"] == "Regione Puglia – piano paesaggistico"
    assert data["source_url"].startswith("https://") and data["measured_at"] is None


async def test_vincolo_not_covered(monkeypatch, registry):
    async def constraint_at(**kwargs):
        return None

    monkeypatch.setattr(opendata_landscape, "constraint_at", constraint_at)
    data = (await call(registry, operazione="vincolo", lat=41.9, lon=12.5, cod_comune="058091")).structured_content
    assert data["coperto"] is False and data["source_url"] is None and data["source_label"]
    assert "vincolato" not in data


@pytest.mark.parametrize("lat, lon", [(91, 10), (-91, 10), (41, 181), (41, -181)])
async def test_coordinates_are_checked(monkeypatch, registry, lat, lon):
    async def constraint_at(**kwargs):  # pragma: no cover
        raise AssertionError("la fonte non va chiamata")

    monkeypatch.setattr(opendata_landscape, "constraint_at", constraint_at)
    result = await call(registry, operazione="vincolo", lat=lat, lon=lon, cod_comune="073027")
    assert result.is_error and text(result).startswith("Parametri non validi per l'operazione «vincolo»: ")


async def test_bad_cod_comune(registry):
    result = await call(registry, operazione="vincolo", lat=40, lon=17, cod_comune="73027")
    assert result.is_error and "serve il codice ISTAT del comune (6 cifre)" in text(result)
