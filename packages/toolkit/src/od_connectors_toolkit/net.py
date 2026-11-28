"""Difese di rete per gli strumenti che accettano indirizzi (``accepts_urls=True``).

Due livelli: ``is_internal_host`` (usato da ``PublicUrl``) rifiuta a vista gli indirizzi interni; ``safe_client``
è il client HTTP che gli strumenti devono usare: risolve il nome, rifiuta ogni indirizzo interno al momento della
connessione (anche dopo un redirect, che sono pochi) e apre il socket sull'indirizzo già controllato. URL,
intestazione Host, SNI e verifica del certificato restano quelli del nome, e le connessioni sono per nome: così
né un nome che punta a una rete interna né un rebinding DNS né un redirect possono raggiungerla.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
import unicodedata
from collections.abc import AsyncIterator, Callable, Collection
from typing import Any

import httpcore
import httpx
from mcp.server.mcpserver.exceptions import ToolError

__all__ = ["MAX_BODY_BYTES", "BodyTooLarge", "CappedClient", "UnsafeAddress", "is_internal_address",
           "is_internal_host", "read_capped", "safe_client"]

_INTERNAL_SUFFIXES = (".localhost", ".local", ".internal", ".localdomain", ".home.arpa", ".lan")


class UnsafeAddress(httpx.TransportError):
    """La richiesta porterebbe a una rete interna: non viene inviata."""


def is_internal_address(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        elif ip.sixtofour is not None:
            ip = ip.sixtofour
    return (
        ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_multicast or ip.is_reserved
        or ip.is_unspecified or not ip.is_global
    )


def _literal(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """L'indirizzo scritto in numeri (anche nelle forme decimale, esadecimale, ottale), o ``None`` se è un nome."""
    host = host.split("%", 1)[0]
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        pass
    try:
        return ipaddress.IPv4Address(socket.inet_aton(host))
    except (OSError, ValueError):
        return None


def is_internal_host(host: str) -> bool:
    """Vero se ``host`` (senza porta) è un indirizzo interno o un nome che lo è di sicuro."""
    host = unicodedata.normalize("NFKC", host.strip()).strip("[]").rstrip(".").lower()
    host = host.replace("。", ".").replace("．", ".").replace("｡", ".")
    if not host:
        return True
    literal = _literal(host)
    if literal is not None:
        return is_internal_address(literal)
    if host == "localhost" or "." not in host or host.endswith(_INTERNAL_SUFFIXES):
        return True
    return False


RESOLVE_TIMEOUT = 5.0


async def _resolve(host: str, port: int) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [info[4][0] for info in infos]


class _VettedBackend(httpcore.AsyncNetworkBackend):
    """Apre i socket solo su indirizzi controllati: risolve, rifiuta se ANCHE UNO è interno, prova in ordine."""

    def __init__(
        self, resolver: Callable[..., Any], inner: httpcore.AsyncNetworkBackend | None,
        exempt: Collection[str],
    ) -> None:
        self._resolver = resolver
        self._inner = inner or httpcore.AnyIOBackend()
        self._exempt = frozenset(exempt)

    def _internal(self, ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
        return str(ip) not in self._exempt and is_internal_address(ip)

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        literal = _literal(host)
        if literal is not None:
            addresses = [literal]
        else:
            if is_internal_host(host):
                raise UnsafeAddress("indirizzo non ammesso")
            try:
                found = await asyncio.wait_for(self._resolver(host, port), RESOLVE_TIMEOUT)
                addresses = [ipaddress.ip_address(a.split("%", 1)[0]) for a in found]
            except (OSError, UnicodeError, ValueError, asyncio.TimeoutError):
                raise httpcore.ConnectError("nome non risolvibile") from None
        if not addresses or any(self._internal(a) for a in addresses):
            raise UnsafeAddress("indirizzo non ammesso")
        last: Exception | None = None
        for address in addresses:
            try:
                return await self._inner.connect_tcp(
                    str(address), port, timeout=timeout, local_address=local_address,
                    socket_options=socket_options)
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                last = exc
        assert last is not None
        raise last

    async def connect_unix_socket(self, path, timeout=None, socket_options=None):
        raise UnsafeAddress("indirizzo non ammesso")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


class _Body(httpx.AsyncByteStream):
    def __init__(self, stream: Any) -> None:
        self._stream = stream

    async def __aiter__(self) -> AsyncIterator[bytes]:
        try:
            async for chunk in self._stream:
                yield chunk
        except httpcore.TimeoutException as exc:
            raise httpx.ReadTimeout(str(exc)) from exc
        except httpcore.NetworkError as exc:
            raise httpx.ReadError(str(exc)) from exc

    async def aclose(self) -> None:
        await self._stream.aclose()


class _SafeTransport(httpx.AsyncBaseTransport):
    """Trasporto httpx su un pool httpcore il cui backend di rete controlla ogni indirizzo."""

    def __init__(self, backend: httpcore.AsyncNetworkBackend) -> None:
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=httpx.create_ssl_context(), network_backend=backend)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        if url.scheme not in ("http", "https") or not url.host:
            raise UnsafeAddress("indirizzo non ammesso")
        outgoing = httpcore.Request(
            method=request.method,
            url=httpcore.URL(scheme=url.raw_scheme, host=url.raw_host, port=url.port, target=url.raw_path),
            headers=request.headers.raw,
            content=request.stream,  # type: ignore[arg-type]
            extensions=request.extensions,
        )
        try:
            response = await self._pool.handle_async_request(outgoing)
        except UnsafeAddress:
            raise
        except httpcore.UnsupportedProtocol as exc:
            raise httpx.UnsupportedProtocol(str(exc)) from exc
        except httpcore.TimeoutException as exc:
            raise httpx.ConnectTimeout(str(exc)) from exc
        except httpcore.ConnectError as exc:
            raise httpx.ConnectError(str(exc)) from exc
        except httpcore.NetworkError as exc:
            raise httpx.ReadError(str(exc)) from exc
        except httpcore.ProtocolError as exc:
            raise httpx.RemoteProtocolError(str(exc)) from exc
        return httpx.Response(
            status_code=response.status,
            headers=response.headers,
            stream=_Body(response.stream),
            extensions=response.extensions,
        )

    async def aclose(self) -> None:
        await self._pool.aclose()


def safe_client(
    *,
    timeout: float = 10.0,
    max_redirects: int = 3,
    headers: dict[str, str] | None = None,
    _backend: httpcore.AsyncNetworkBackend | None = None,
    _resolver: Callable[..., Any] | None = None,
    _exempt: Collection[str] = (),
) -> httpx.AsyncClient:
    """Il client HTTP per gli indirizzi scelti da chi chiama. Nessun proxy dell'ambiente, pochi redirect.

    Ogni richiesta, anche quelle di paginazione o di redirect, deve passare da qui. I parametri col trattino
    basso servono ai test.
    """
    backend = _VettedBackend(_resolver or _resolve, _backend, _exempt)
    return httpx.AsyncClient(
        transport=_SafeTransport(backend),
        follow_redirects=True,
        max_redirects=max_redirects,
        timeout=timeout,
        trust_env=False,
        headers={"User-Agent": "od-connectors", **(headers or {})},
    )


MAX_BODY_BYTES = 5 * 1024 * 1024  # tetto predefinito per il corpo di una risposta


class BodyTooLarge(ToolError):
    """La risposta supera il tetto: si smette di leggerla. Il messaggio è fisso, in italiano."""


def _too_large(limit: int) -> BodyTooLarge:
    return BodyTooLarge(f"La risposta è troppo grande (oltre {limit // (1024 * 1024) or limit} "
                        f"{'MB' if limit >= 1024 * 1024 else 'byte'}): restringi la richiesta.")


async def read_capped(response: httpx.Response, limit_bytes: int | None = None) -> bytes:
    """Legge il corpo di una risposta in streaming e si ferma oltre ``limit_bytes`` (``MAX_BODY_BYTES``).

    Il tetto vale per i byte DECODIFICATI (una risposta compressa non può gonfiarsi oltre): si conta ciò che si
    leggerebbe. ``response`` va aperta con ``client.stream(...)``.
    """
    limit = MAX_BODY_BYTES if limit_bytes is None else limit_bytes
    declared = response.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        raise _too_large(limit)
    body = bytearray()
    async for chunk in response.aiter_bytes():
        body += chunk
        if len(body) > limit:
            raise _too_large(limit)
    return bytes(body)


class CappedClient:
    """Avvolge un client (``safe_client``): ``get`` e ``post`` leggono con ``read_capped`` e danno una Response."""

    def __init__(self, inner: httpx.AsyncClient, limit_bytes: int | None = None) -> None:
        self._inner = inner
        self._limit = limit_bytes

    async def get(self, url: str, **kwargs: Any) -> httpx.Response:
        return await self._send("GET", url, **kwargs)

    async def post(self, url: str, **kwargs: Any) -> httpx.Response:
        return await self._send("POST", url, **kwargs)

    async def _send(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        """Una richiesta con i salti di redirect seguiti a mano: nessun corpo, nemmeno quello di un redirect,
        viene letto senza tetto (httpx, da solo, legge per intero i corpi dei salti intermedi)."""
        request = self._inner.build_request(method, url, **kwargs)
        follow = self._inner.follow_redirects
        hops = 0
        while True:
            response = await self._inner.send(request, stream=True, follow_redirects=False)
            try:
                location = response.headers.get("location")
                if not (follow and response.is_redirect and location):
                    content = await read_capped(response, self._limit)
                    skip = {"content-encoding", "content-length", "transfer-encoding"}
                    headers = [(k, v) for k, v in response.headers.multi_items() if k.lower() not in skip]
                    return httpx.Response(response.status_code, headers=headers, content=content,
                                          request=response.request)
                if hops >= self._inner.max_redirects:
                    raise httpx.TooManyRedirects(
                        f"Troppi redirect (oltre {self._inner.max_redirects}).", request=request)
                target = request.url.join(location)
                request = self._redirected(request, response.status_code, target)
                hops += 1
            finally:
                await response.aclose()  # il corpo di un salto non si legge: la connessione si chiude

    @staticmethod
    def _redirected(request: httpx.Request, status: int, target: httpx.URL) -> httpx.Request:
        """La richiesta del salto successivo: come httpx (301/302/303 diventano GET), senza credenziali tra host."""
        method = request.method
        keep_body = status in (307, 308)
        if not keep_body and method != "HEAD":
            method = "GET"
        headers = httpx.Headers(request.headers)
        headers.pop("host", None)
        if not keep_body or method == "GET":
            for name in ("content-length", "content-type", "transfer-encoding"):
                headers.pop(name, None)
        if (request.url.scheme, request.url.host, request.url.port) != (target.scheme, target.host, target.port):
            headers.pop("authorization", None)
            headers.pop("cookie", None)
        content = request.content if keep_body and method != "GET" else None
        return httpx.Request(method, target, headers=headers, content=content)

    async def aclose(self) -> None:
        await self._inner.aclose()
