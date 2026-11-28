"""Difese di rete per gli strumenti che accettano indirizzi (``accepts_urls=True``).

Due livelli: ``is_internal_host`` (usato da ``PublicUrl``) rifiuta a vista gli indirizzi interni; ``safe_client``
è il client HTTP che gli strumenti devono usare: risolve il nome, rifiuta ogni indirizzo interno al momento della
connessione (anche dopo un redirect, che sono pochi) e si connette all'indirizzo già controllato, così né un
nome che punta a una rete interna né un rebinding DNS né un redirect possono raggiungerla.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Callable
from typing import Any

import httpx

__all__ = ["UnsafeAddress", "is_internal_address", "is_internal_host", "safe_client"]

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
    host = host.strip().strip("[]").rstrip(".").lower()
    if not host:
        return True
    literal = _literal(host)
    if literal is not None:
        return is_internal_address(literal)
    if host == "localhost" or "." not in host or host.endswith(_INTERNAL_SUFFIXES):
        return True
    return False


async def _resolve(host: str, port: int) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [info[4][0] for info in infos]


class _SafeTransport(httpx.AsyncBaseTransport):
    def __init__(self, inner: httpx.AsyncBaseTransport | None, resolver: Callable[..., Any]) -> None:
        self._inner = inner or httpx.AsyncHTTPTransport()
        self._resolver = resolver

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        port = request.url.port or (443 if request.url.scheme == "https" else 80)
        if request.url.scheme not in ("http", "https") or not host:
            raise UnsafeAddress("indirizzo non ammesso")
        if _literal(host) is not None:
            if is_internal_host(host):
                raise UnsafeAddress("indirizzo non ammesso")
            return await self._inner.handle_async_request(request)
        if is_internal_host(host):
            raise UnsafeAddress("indirizzo non ammesso")
        addresses = await self._resolver(host, port)
        parsed = [ipaddress.ip_address(a.split("%", 1)[0]) for a in addresses]
        if not parsed or any(is_internal_address(a) for a in parsed):
            raise UnsafeAddress("indirizzo non ammesso")
        # Ci si connette all'indirizzo già controllato; intestazione Host e SNI restano quelli del nome.
        pinned = request.url.copy_with(host=str(parsed[0]))
        request.url = pinned
        request.extensions = {**request.extensions, "sni_hostname": host}
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self._inner.aclose()


def safe_client(
    *,
    timeout: float = 10.0,
    max_redirects: int = 3,
    headers: dict[str, str] | None = None,
    _inner: httpx.AsyncBaseTransport | None = None,
    _resolver: Callable[..., Any] | None = None,
) -> httpx.AsyncClient:
    """Il client HTTP per gli indirizzi scelti da chi chiama. Nessun proxy dell'ambiente, pochi redirect."""
    return httpx.AsyncClient(
        transport=_SafeTransport(_inner, _resolver or _resolve),
        follow_redirects=True,
        max_redirects=max_redirects,
        timeout=timeout,
        trust_env=False,
        headers={"User-Agent": "od-connectors", **(headers or {})},
    )
