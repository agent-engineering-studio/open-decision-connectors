"""L'applicazione ASGI: un server MCP su ``/mcp``, ``/healthz``, token opzionale, controllo all'avvio."""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Mapping
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any

from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.transport_security import TransportSecuritySettings
from od_connectors_toolkit import MAX_OPERATIONS, TEMI, ToolRegistry, assert_flat_schema
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from od_connectors_server.registry import Register

log = logging.getLogger("od_connectors_server")

E_UNKNOWN = "{name}: strumento non registrato"
E_SOURCE = "{name}: il metadato «source» deve essere «{name}»"
E_URLS = "{name}: manca il metadato «accepts_urls» (vero o falso)"
E_LIBRARIES = "{name}: manca il metadato «libraries»"
E_ONE_OF = "{name}: lo strumento non dichiara l'elenco delle operazioni (da 1 a 3)"
E_UNEXPECTED = "{name}: strumento registrato ma non previsto"
E_FLAT = "{name}: lo schema contiene costrutti non ammessi (oneOf, anyOf, allOf, $ref)"
E_TEMI = "{name}: «temi» deve essere un elenco non vuoto di temi tra: {elenco}"
E_UNDECLARED_URL = "{name}: accetta indirizzi ({param}) ma dichiara accepts_urls falso"
E_UNAUTHORIZED = "Credenziale mancante o non valida."

# Gli stessi parametri-indirizzo che il toolkit riconosce quando registra uno strumento.
_URL_FIELDS = {"url", "urls", "portale"}


def _is_url_param(param: str) -> bool:
    return param in _URL_FIELDS or param.endswith(("_url", "_urls"))


def _operations(schema: Any) -> list[str] | None:
    """Le operazioni dichiarate dallo schema piatto (``operazione`` con un ``enum`` da 1 a 3 nomi)."""
    properties = schema.get("properties") if isinstance(schema, dict) else None
    operazione = properties.get("operazione") if isinstance(properties, dict) else None
    names = operazione.get("enum") if isinstance(operazione, dict) else None
    if not isinstance(names, list) or not 1 <= len(names) <= MAX_OPERATIONS:
        return None
    if not all(isinstance(n, str) for n in names):
        return None
    return names


async def check_tools(registry: ToolRegistry, names: Collection[str]) -> list[str]:
    """I messaggi d'errore degli strumenti non conformi (lista vuota se tutto è in regola).

    Si controlla ogni strumento registrato, non solo quelli attesi: l'insieme deve coincidere con ``names``.
    """
    listed = {tool.name: tool for tool in registry.list_tools()}
    expected = set(names)
    errors: list[str] = []
    for name in sorted(expected | set(listed)):
        tool = listed.get(name)
        if tool is None:
            errors.append(E_UNKNOWN.format(name=name))
            continue
        if name not in expected:
            errors.append(E_UNEXPECTED.format(name=name))
        meta = tool.meta or {}
        if meta.get("source") != name:
            errors.append(E_SOURCE.format(name=name))
        accepts_urls = meta.get("accepts_urls")
        if not isinstance(accepts_urls, bool):
            errors.append(E_URLS.format(name=name))
        libraries = meta.get("libraries")
        if not isinstance(libraries, list) or not libraries:
            errors.append(E_LIBRARIES.format(name=name))
        operations = _operations(tool.input_schema)
        if operations is None:
            errors.append(E_ONE_OF.format(name=name))
        try:
            assert_flat_schema(tool.input_schema)
        except ValueError:
            errors.append(E_FLAT.format(name=name))
        temi = meta.get("temi")
        if not isinstance(temi, list) or not temi or not all(isinstance(t, str) and t in TEMI for t in temi):
            errors.append(E_TEMI.format(name=name, elenco=", ".join(TEMI)))
        if operations is not None and accepts_urls is False:
            properties = tool.input_schema.get("properties", {})
            url_param = next((p for p in properties if _is_url_param(p)), None)
            if url_param is not None:
                errors.append(E_UNDECLARED_URL.format(name=name, param=url_param))
    return errors


class _BearerToken:
    """Middleware ASGI puro: ogni percorso tranne ``/healthz`` richiede ``Authorization: Bearer <token>``."""

    OPEN_PATHS = frozenset({"/healthz"})

    def __init__(self, app: ASGIApp, token: str) -> None:
        self.app = app
        self._token = token.encode()

    def _allowed(self, scope: Scope) -> bool:
        for key, value in scope["headers"]:
            if key == b"authorization":
                scheme, _, credential = value.partition(b" ")
                return scheme.lower() == b"bearer" and hmac.compare_digest(credential, self._token)
        return False

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket") or scope.get("path") in self.OPEN_PATHS:
            await self.app(scope, receive, send)
            return
        if self._allowed(scope):
            await self.app(scope, receive, send)
            return
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        body = json.dumps({"error": E_UNAUTHORIZED}).encode()
        await send({"type": "http.response.start", "status": 401, "headers": [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
            (b"www-authenticate", b"Bearer"),
        ]})
        await send({"type": "http.response.body", "body": body})


class _NoStream:
    """Middleware ASGI puro: ``GET /mcp`` (il flusso SSE del protocollo) non si apre mai: 405.

    Il server risponde in JSON a ogni POST e non invia notifiche: un flusso non servirebbe a nulla e resterebbe
    aperto per sempre. Il protocollo permette di rifiutarlo con 405.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("method") == "GET" and scope.get("path") == "/mcp":
            body = json.dumps({"error": "Questo server non apre flussi: usare POST."}).encode()
            await send({"type": "http.response.start", "status": 405, "headers": [
                (b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
                (b"allow", b"POST")]})
            await send({"type": "http.response.body", "body": body})
            return
        await self.app(scope, receive, send)


async def _healthz(request: Request) -> JSONResponse:
    return JSONResponse({"status": "ok"})


def _server(registry: ToolRegistry) -> Server:
    async def on_list_tools(ctx: Any, params: Any) -> types.ListToolsResult:
        return types.ListToolsResult(tools=registry.list_tools())

    async def on_call_tool(ctx: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
        return await registry.call_tool(params.name, params.arguments)

    return Server("od-connectors", on_list_tools=on_list_tools, on_call_tool=on_call_tool)


async def _guarded(hook: Callable[[], Awaitable[None]]) -> None:
    """Un lavoro di avvio che fallisce non ferma il server: si registra solo il tipo dell'errore."""
    try:
        await hook()
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        log.warning("Lavoro di avvio fallito: %s", type(exc).__name__)


def build_app(registrars: Mapping[str, Register], *, token: str | None = None) -> Starlette:
    registry = ToolRegistry()
    stack = AsyncExitStack()
    for register in registrars.values():
        register(registry, stack)
    server = _server(registry)
    app = server.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    names = list(registrars)

    @asynccontextmanager
    async def lifespan(_: Starlette) -> AsyncIterator[None]:
        async with stack:  # si chiude anche se il controllo fallisce
            errors = await check_tools(registry, names)
            if errors:
                raise RuntimeError("Strumenti non conformi: " + "; ".join(errors))
            if not token:
                log.warning(
                    "OD_CONNECTORS_TOKEN non è impostato: il server non chiede alcuna credenziale. "
                    "Va eseguito solo su una rete interna, mai esposto su Internet."
                )
            background = [asyncio.ensure_future(_guarded(hook)) for hook in registry.startup_hooks()]
            try:
                async with server.session_manager.run():
                    yield
            finally:  # i lavori di avvio non bloccano la partenza e si fermano con il server
                for task in background:
                    task.cancel()
                await asyncio.gather(*background, return_exceptions=True)

    app.router.lifespan_context = lifespan
    app.router.routes.insert(0, Route("/healthz", _healthz, methods=["GET"]))
    app.add_middleware(_NoStream)  # più interno della credenziale: prima 401, poi 405
    if token:
        app.add_middleware(_BearerToken, token=token)
    return app
