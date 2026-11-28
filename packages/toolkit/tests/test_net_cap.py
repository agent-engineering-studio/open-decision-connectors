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


# --- redirect: ogni salto è limitato come la risposta finale ---------------------------------------------------


def redirecting(first_body, hops: int = 1, status: int = 301):
    """Un server che reindirizza ``hops`` volte (corpo ``first_body``) e poi risponde 200."""
    seen: list[str] = []

    def handler(request):
        seen.append(str(request.url))
        if len(seen) <= hops:
            headers = {"location": f"/salto{len(seen)}"}
            if isinstance(first_body, bytes):
                return httpx.Response(status, headers=headers, content=first_body)
            return httpx.Response(status, headers=headers, stream=first_body)
        return httpx.Response(200, content=b"finale")

    return handler, seen


def following(handler, max_redirects: int = 3) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True,
                             max_redirects=max_redirects)


async def test_redirect_body_is_never_buffered():
    body = Counting(chunks=1000, size=1_000_000)  # 1 GB
    handler, seen = redirecting(body)
    capped = CappedClient(following(handler), limit_bytes=1000)
    response = await capped.get("https://a.it/inizio")
    assert response.status_code == 200 and response.content == b"finale"
    assert seen == ["https://a.it/inizio", "https://a.it/salto1"] and str(response.url) == "https://a.it/salto1"
    assert body.read == 0


async def test_redirect_gzip_bomb_body_is_not_decoded():
    bomb = gzip.compress(b"\0" * 50_000_000)

    class Bomb(httpx.AsyncByteStream):
        def __init__(self) -> None:
            self.read = 0

        async def __aiter__(self):
            self.read += len(bomb)
            yield bomb

    stream = Bomb()

    def handler(request):
        if request.url.path == "/inizio":
            return httpx.Response(301, headers={"location": "/fine", "content-encoding": "gzip"}, stream=stream)
        return httpx.Response(200, content=b"ok")

    capped = CappedClient(following(handler), limit_bytes=1000)
    assert (await capped.get("https://a.it/inizio")).content == b"ok"
    assert stream.read == 0


async def test_final_body_is_still_capped_after_a_redirect():
    handler, _ = redirecting(b"", hops=1)

    def big(request):
        return httpx.Response(200, content=b"x" * 50) if request.url.path == "/salto1" else handler(request)

    capped = CappedClient(following(big), limit_bytes=10)
    with pytest.raises(BodyTooLarge):
        await capped.get("https://a.it/inizio")


async def test_redirects_stop_at_the_client_limit():
    handler, seen = redirecting(b"", hops=10)
    capped = CappedClient(following(handler, max_redirects=3))
    with pytest.raises(httpx.TooManyRedirects):
        await capped.get("https://a.it/inizio")
    assert len(seen) == 4  # la richiesta e 3 salti


async def test_redirect_to_another_host_drops_credentials():
    seen = []

    def handler(request):
        seen.append((request.url.host, request.headers.get("authorization")))
        if request.url.host == "a.it":
            return httpx.Response(302, headers={"location": "https://b.it/x"})
        return httpx.Response(200, content=b"ok")

    capped = CappedClient(following(handler))
    await capped.get("https://a.it/", headers={"Authorization": "Bearer segreto"})
    assert seen == [("a.it", "Bearer segreto"), ("b.it", None)]


async def test_post_redirect_307_keeps_method_and_body_302_becomes_get():
    seen = []

    def handler(request):
        seen.append((request.method, request.content))
        if request.url.path == "/307":
            return httpx.Response(307, headers={"location": "/dest"})
        if request.url.path == "/302":
            return httpx.Response(302, headers={"location": "/dest"})
        return httpx.Response(200, content=b"ok")

    capped = CappedClient(following(handler))
    await capped.post("https://a.it/307", content=b"dati")
    await capped.post("https://a.it/302", content=b"dati")
    assert seen == [("POST", b"dati"), ("POST", b"dati"), ("POST", b"dati"), ("GET", b"")]


async def test_client_that_does_not_follow_redirects_returns_the_redirect():
    handler, seen = redirecting(b"", hops=1)
    plain = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    response = await CappedClient(plain).get("https://a.it/inizio")
    assert response.status_code == 301 and len(seen) == 1
