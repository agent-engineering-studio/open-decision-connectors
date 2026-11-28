"""``read_capped`` e ``CappedClient``: il corpo si ferma al tetto, anche se compresso."""

from __future__ import annotations

import gzip

import httpx
import pytest

from od_connectors_toolkit import MAX_BODY_BYTES, BodyTooLarge, CappedClient, read_capped
from od_connectors_toolkit import net


class Counting(httpx.AsyncByteStream):
    def __init__(self, chunks: int, size: int) -> None:
        self.chunks, self.size, self.read = chunks, size, 0

    async def __aiter__(self):
        for _ in range(self.chunks):
            self.read += self.size
            yield b"x" * self.size


def client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_default_cap_is_5_mib():
    assert MAX_BODY_BYTES == 5 * 1024 * 1024


async def test_small_body_is_returned():
    async with client(lambda r: httpx.Response(200, content=b"ciao")) as c:
        async with c.stream("GET", "https://a.it/") as r:
            assert await read_capped(r, 10) == b"ciao"


async def test_stops_reading_near_the_cap_with_an_italian_error():
    stream = Counting(chunks=1000, size=1000)
    async with client(lambda r: httpx.Response(200, stream=stream)) as c:
        async with c.stream("GET", "https://a.it/") as r:
            with pytest.raises(BodyTooLarge) as err:
                await read_capped(r, 10_000)
    assert "troppo grande" in str(err.value)
    assert stream.read <= 10_000 + 1000  # al massimo un pezzo oltre il tetto, non 1 MB


async def test_declared_length_over_the_cap_is_refused_without_reading():
    stream = Counting(chunks=5, size=10)
    async with client(lambda r: httpx.Response(200, stream=stream, headers={"content-length": "999999"})) as c:
        async with c.stream("GET", "https://a.it/") as r:
            with pytest.raises(BodyTooLarge):
                await read_capped(r, 1000)
    assert stream.read == 0


async def test_gzip_bomb_is_capped_on_decoded_size():
    bomb = gzip.compress(b"\0" * 50_000_000)  # pochi KB compressi, 50 MB decodificati
    assert len(bomb) < 100_000
    async with client(lambda r: httpx.Response(200, content=bomb, headers={"content-encoding": "gzip"})) as c:
        async with c.stream("GET", "https://a.it/") as r:
            with pytest.raises(BodyTooLarge):
                await read_capped(r, 1_000_000)


async def test_default_limit_is_read_at_call_time(monkeypatch):
    monkeypatch.setattr(net, "MAX_BODY_BYTES", 5)
    async with client(lambda r: httpx.Response(200, content=b"123456")) as c:
        async with c.stream("GET", "https://a.it/") as r:
            with pytest.raises(BodyTooLarge):
                await read_capped(r)


async def test_capped_client_get_and_post_return_responses():
    seen = []

    def handler(request):
        seen.append(request.method)
        return httpx.Response(200, json={"ok": True}, headers={"x-a": "1"})

    capped = CappedClient(client(handler), limit_bytes=100)
    got = await capped.get("https://a.it/x", params={"q": "1"})
    posted = await capped.post("https://a.it/y", json={"a": 1})
    assert got.json() == {"ok": True} and got.headers["x-a"] == "1" and str(got.url) == "https://a.it/x?q=1"
    assert posted.status_code == 200 and seen == ["GET", "POST"]
    await capped.aclose()


async def test_capped_client_raises_over_the_cap():
    capped = CappedClient(client(lambda r: httpx.Response(200, content=b"x" * 50)), limit_bytes=10)
    with pytest.raises(BodyTooLarge):
        await capped.get("https://a.it/")
