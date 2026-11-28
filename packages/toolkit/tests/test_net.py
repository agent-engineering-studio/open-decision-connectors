import httpx
import pytest

from od_connectors_toolkit import UnsafeAddress, safe_client


def client(resolver, routes=None):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if routes and request.url.host in routes:
            return routes[request.url.host]
        return httpx.Response(200, text="ok")

    async def resolve(host, port):
        return resolver(host)

    return safe_client(_inner=httpx.MockTransport(handler), _resolver=resolve), seen


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/", "http://169.254.169.254/latest", "http://10.1.2.3/", "http://[::1]/",
    "http://localhost/", "http://0x7f.1/", "http://redis/", "http://[::ffff:10.0.0.1]/",
])
async def test_internal_literals_and_names_are_refused_without_resolving(url):
    def never(host):
        raise AssertionError("non si risolve")

    c, seen = client(never)
    with pytest.raises(UnsafeAddress):
        await c.get(url)
    assert seen == []


async def test_name_resolving_to_loopback_is_refused():
    c, seen = client(lambda host: ["127.0.0.1"])
    with pytest.raises(UnsafeAddress):
        await c.get("https://dati.esempio.it/x")
    assert seen == []


async def test_any_internal_address_among_several_refuses():
    c, seen = client(lambda host: ["93.184.216.34", "10.0.0.1"])
    with pytest.raises(UnsafeAddress):
        await c.get("https://dati.esempio.it/x")


async def test_public_name_connects_to_the_checked_address_keeping_host():
    c, seen = client(lambda host: ["93.184.216.34"])
    response = await c.get("https://dati.esempio.it/x?y=1")
    assert response.status_code == 200
    [request] = seen
    assert request.url.host == "93.184.216.34" and request.url.path == "/x"
    assert request.headers["host"] == "dati.esempio.it"
    assert request.extensions["sni_hostname"] == "dati.esempio.it"


async def test_redirect_to_a_private_address_is_refused():
    routes = {"93.184.216.34": httpx.Response(302, headers={"location": "http://169.254.169.254/latest"})}
    c, seen = client(lambda host: ["93.184.216.34"], routes)
    with pytest.raises(UnsafeAddress):
        await c.get("https://dati.esempio.it/x")
    assert [r.url.host for r in seen] == ["93.184.216.34"]


async def test_redirect_to_a_name_that_rebinds_is_refused():
    routes = {"93.184.216.34": httpx.Response(302, headers={"location": "https://trappola.esempio.it/"})}
    answers = {"dati.esempio.it": ["93.184.216.34"], "trappola.esempio.it": ["192.168.0.9"]}
    c, seen = client(lambda host: answers[host], routes)
    with pytest.raises(UnsafeAddress):
        await c.get("https://dati.esempio.it/x")


async def test_redirects_are_limited():
    routes = {"93.184.216.34": httpx.Response(302, headers={"location": "https://dati.esempio.it/ancora"})}
    c, seen = client(lambda host: ["93.184.216.34"], routes)
    with pytest.raises(httpx.TooManyRedirects):
        await c.get("https://dati.esempio.it/x")
    assert len(seen) == 4


async def test_other_schemes_are_refused():
    c, seen = client(lambda host: ["93.184.216.34"])
    with pytest.raises(Exception):
        await c.get("file:///etc/passwd")
    assert seen == []
