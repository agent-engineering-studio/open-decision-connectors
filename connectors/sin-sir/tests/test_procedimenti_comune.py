"""``SinSirClient.procedimenti_comune``: metodo pubblico (prima ``_procedimenti_comune``), risposte simulate."""

from __future__ import annotations

from urllib.parse import parse_qs

import httpx
import pytest

from opendata_sin_sir import SinSirClient


@pytest.fixture(autouse=True)
def _fresh_cache():
    SinSirClient._cache.clear()
    yield
    SinSirClient._cache.clear()


async def test_procedimenti_comune_is_public(httpx_mock) -> None:
    httpx_mock.add_response(json={"count": 25})
    httpx_mock.add_response(json={"count": 9})
    async with SinSirClient() as c:
        assert await c.procedimenti_comune("073027") == (25, 9)
    total, contaminated = (parse_qs(r.url.query.decode()) for r in httpx_mock.get_requests())
    assert total["where"] == ["comune_istat='073027'"] and total["returnCountOnly"] == ["true"]
    assert contaminated["where"] == ["comune_istat='073027' AND stato_cont_corr='CONT'"]


async def test_procedimenti_comune_is_cached_per_comune(httpx_mock) -> None:
    httpx_mock.add_response(json={"count": 3})
    httpx_mock.add_response(json={"count": 1})
    async with SinSirClient() as c:
        assert await c.procedimenti_comune("073027") == (3, 1)
        assert await c.procedimenti_comune("073027") == (3, 1)
    assert len(httpx_mock.get_requests()) == 2


@pytest.mark.parametrize("cod", ["", "x", "73027", "0730270", "07302a", "073027' OR 1=1 --", "０７３０２７", None, 73027])
async def test_procedimenti_comune_rejects_anything_but_six_digits(httpx_mock, cod) -> None:
    async with SinSirClient() as c:
        with pytest.raises(ValueError):
            await c.procedimenti_comune(cod)  # type: ignore[arg-type]
    assert not httpx_mock.get_requests()


async def test_procedimenti_comune_network_error_is_an_httpx_error(httpx_mock) -> None:
    httpx_mock.add_response(status_code=500)
    async with SinSirClient() as c:
        with pytest.raises(httpx.HTTPError):
            await c.procedimenti_comune("073027")
