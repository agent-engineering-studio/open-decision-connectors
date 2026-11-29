"""``safe_client`` contro un ascoltatore vero su 127.0.0.1 (esentato dal controllo solo nei test)."""

import http.server
import socketserver
import threading

import httpcore
import httpx
import pytest

from od_connectors_toolkit import UnsafeAddress, safe_client

PUBLIC = "93.184.216.34"


class Listener(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True

    def __init__(self) -> None:
        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(handler) -> None:  # noqa: N805
                self.hits.append((handler.path, handler.headers.get("Host")))
                location = self.redirects.get(handler.path)
                if location:
                    handler.send_response(302)
                    handler.send_header("Location", location)
                    handler.send_header("Content-Length", "0")
                    handler.end_headers()
                    return
                body = b"ok"
                handler.send_response(200)
                handler.send_header("Content-Length", str(len(body)))
                handler.end_headers()
                handler.wfile.write(body)

            def log_message(handler, *args) -> None:  # noqa: N805
                pass

        super().__init__(("127.0.0.1", 0), Handler)
        self.hits: list[tuple[str, str | None]] = []
        self.redirects: dict[str, str] = {}
        self.connections = 0
        threading.Thread(target=lambda: self.serve_forever(0.01), daemon=True).start()

    def get_request(self):
        self.connections += 1
        return super().get_request()


@pytest.fixture
def listener():
    server = Listener()
    yield server
    server.shutdown()
    server.server_close()


def client(listener, resolver, **kw):
    async def resolve(host, port):
        return resolver(host)

    return safe_client(_resolver=resolve, _exempt={"127.0.0.1"}, **kw)


def url(listener, host="dati.esempio.it", path="/x"):
    return f"http://{host}:{listener.server_address[1]}{path}"


@pytest.mark.parametrize("target", [
    "http://169.254.169.254/latest", "http://10.1.2.3/", "http://[::1]/", "http://localhost/",
    "http://0x7f.1/", "http://redis/", "http://[::ffff:10.0.0.1]/", "http://192.168.0.9/",
])
async def test_internal_literals_and_names_are_refused_without_resolving(listener, target):
    def never(host):
        raise AssertionError("non si risolve")

    async def resolve(host, port):
        never(host)

    async with safe_client(_resolver=resolve) as c:
        with pytest.raises((UnsafeAddress, httpx.InvalidURL)):  # httpx stesso rifiuta alcune forme
            await c.get(target)


async def test_name_resolving_to_internal_address_is_refused():
    async def resolve(host, port):
        return ["10.0.0.1"]

    async with safe_client(_resolver=resolve) as c:
        with pytest.raises(UnsafeAddress):
            await c.get("https://dati.esempio.it/x")


async def test_any_internal_address_among_several_refuses(listener):
    async with client(listener, lambda host: [PUBLIC, "192.168.0.9"]) as c:
        with pytest.raises(UnsafeAddress):
            await c.get(url(listener))
    assert listener.hits == []


async def test_connects_to_the_vetted_address_and_keeps_the_name(listener):
    async with client(listener, lambda host: ["127.0.0.1"]) as c:
        response = await c.get(url(listener) + "?y=1")
    assert response.status_code == 200 and response.text == "ok"
    assert response.url.host == "dati.esempio.it"  # mai l'indirizzo
    assert response.request.url.host == "dati.esempio.it"
    assert listener.hits == [("/x?y=1", f"dati.esempio.it:{listener.server_address[1]}")]


async def test_one_unexempted_internal_address_refuses_the_whole_answer(listener):
    async with client(listener, lambda host: ["127.0.0.1", "127.0.0.2"]) as c:
        with pytest.raises(UnsafeAddress):
            await c.get(url(listener))


async def test_two_names_on_one_address_never_share_a_connection(listener):
    async with client(listener, lambda host: ["127.0.0.1"]) as c:
        await c.get(url(listener, "uno.esempio.it"))
        await c.get(url(listener, "uno.esempio.it", "/y"))
        assert listener.connections == 1  # lo stesso nome riusa la connessione
        await c.get(url(listener, "due.esempio.it"))
    assert listener.connections == 2


async def test_tls_uses_the_hostname_not_the_address():
    """Il pool di httpcore apre il socket su ``connect_tcp(host)`` e avvia TLS con il nome dell'origine."""
    seen: dict[str, object] = {}

    class Stream(httpcore.AsyncNetworkStream):
        async def start_tls(self, ssl_context, server_hostname=None, timeout=None):
            seen["server_hostname"] = server_hostname
            raise httpcore.ConnectError("fine della prova")

        async def read(self, max_bytes, timeout=None):
            return b""

        async def write(self, buffer, timeout=None):
            return None

        async def aclose(self):
            return None

        def get_extra_info(self, info):
            return None

    class Backend(httpcore.AsyncNetworkBackend):
        async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
            seen["connect"] = host
            return Stream()

        async def sleep(self, seconds):
            return None

    async def resolve(host, port):
        return [PUBLIC]

    async with safe_client(_backend=Backend(), _resolver=resolve) as c:
        with pytest.raises(httpx.ConnectError):
            await c.get("https://dati.esempio.it/x")
    assert seen == {"connect": PUBLIC, "server_hostname": "dati.esempio.it"}


async def test_redirect_to_a_private_address_is_refused(listener):
    listener.redirects["/x"] = "http://169.254.169.254/latest"
    async with client(listener, lambda host: ["127.0.0.1"]) as c:
        with pytest.raises(UnsafeAddress):
            await c.get(url(listener))
    assert [h[0] for h in listener.hits] == ["/x"]


async def test_redirect_to_a_name_that_rebinds_is_refused(listener):
    listener.redirects["/x"] = "http://trappola.esempio.it/"
    answers = {"dati.esempio.it": ["127.0.0.1"], "trappola.esempio.it": ["192.168.0.9"]}
    async with client(listener, lambda host: answers[host]) as c:
        with pytest.raises(UnsafeAddress):
            await c.get(url(listener))


async def test_relative_redirect_stays_on_the_name(listener):
    listener.redirects["/x"] = "/y"
    async with client(listener, lambda host: ["127.0.0.1"]) as c:
        response = await c.get(url(listener))
    assert response.url.host == "dati.esempio.it" and response.url.path == "/y"


async def test_redirects_are_limited(listener):
    listener.redirects["/x"] = "/x"
    async with client(listener, lambda host: ["127.0.0.1"]) as c:
        with pytest.raises(httpx.TooManyRedirects):
            await c.get(url(listener))
    assert len(listener.hits) == 4


async def test_resolution_failure_is_a_connect_error(listener):
    async def broken(host, port):
        raise OSError("nessun nome")

    async with safe_client(_resolver=broken) as c:
        with pytest.raises(httpx.ConnectError):
            await c.get("https://dati.esempio.it/x")


async def test_other_schemes_are_refused(listener):
    async with client(listener, lambda host: ["127.0.0.1"]) as c:
        with pytest.raises((UnsafeAddress, httpx.UnsupportedProtocol)):
            await c.get("file:///etc/passwd")
