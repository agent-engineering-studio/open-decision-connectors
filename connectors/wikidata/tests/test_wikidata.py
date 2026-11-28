"""Tests for the Wikidata SPARQL client."""

from __future__ import annotations

from pytest_httpx import HTTPXMock

from opendata_wikidata import comune_by_istat


# ── Wikidata ────────────────────────────────────────────────────────


async def test_wikidata_comune(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(json={"results": {"bindings": [{
        "item": {"value": "http://www.wikidata.org/entity/Q42"},
        "itemLabel": {"value": "Gioia del Colle"},
        "population": {"value": "27889"},
        "area": {"value": "206.5"},
    }]}})
    out = await comune_by_istat("072021")
    assert out is not None
    assert out["qid"] == "Q42"
    assert out["population"] == 27889
    assert out["area_km2"] == 206.5


async def test_wikidata_none_on_empty(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(json={"results": {"bindings": []}})
    assert await comune_by_istat("000000") is None
