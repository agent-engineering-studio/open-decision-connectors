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


async def test_fetch_comune_raises_on_a_source_failure(httpx_mock: HTTPXMock) -> None:
    import pytest

    from opendata_wikidata import WikidataError, fetch_comune

    httpx_mock.add_response(status_code=429)
    with pytest.raises(WikidataError):
        await fetch_comune("072021")
    httpx_mock.add_response(content=b"<html>")
    with pytest.raises(WikidataError):
        await fetch_comune("072021")


async def test_fetch_comune_none_only_when_there_is_no_comune(httpx_mock: HTTPXMock) -> None:
    from opendata_wikidata import fetch_comune

    httpx_mock.add_response(json={"results": {"bindings": []}})
    assert await fetch_comune("000000") is None


async def test_comune_by_istat_keeps_the_best_effort_behaviour(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(status_code=503)
    assert await comune_by_istat("072021") is None
