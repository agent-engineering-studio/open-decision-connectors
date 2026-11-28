from __future__ import annotations

import logging
from contextlib import AsyncExitStack

import httpx
import pytest
from od_connectors_toolkit import ToolRegistry
from starlette.testclient import TestClient

import fakes
from conftest import call, list_tools, serve
from od_connectors_server.app import build_app, check_tools
from od_connectors_server.registry import load_registrars

TEMI_MESSAGE = ("«temi» deve essere un elenco non vuoto di temi tra: dati-aperti, popolazione, "
                "finanza-pubblica, investimenti, ambiente, territorio, mobilita, servizi")


@pytest.fixture(scope="module")
def base():
    with serve(build_app(fakes.FAKES)) as url:
        yield url


def test_healthz(base):
    response = httpx.get(f"{base}/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}  # solo vivo: niente elenco, versioni o configurazione


async def test_mcp_lists_tools_with_meta(base):
    tools = {t.name: t for t in await list_tools(f"{base}/mcp")}
    assert set(tools) == {"alfa", "beta"}
    assert tools["beta"].meta == {"source": "beta", "libraries": ["opendata-beta"], "accepts_urls": True,
                                  "temi": ["dati-aperti"]}


async def test_failing_tool_does_not_break_others(base):
    assert (await call(f"{base}/mcp", "alfa", {"operazione": "rotto"})).is_error
    assert not (await call(f"{base}/mcp", "alfa", {"operazione": "eco", "testo": "x"})).is_error


def test_token_guards_mcp():
    with serve(build_app(fakes.FAKES, token="s3greto")) as url:
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        headers = {"accept": "application/json, text/event-stream"}
        for auth in (None, "Bearer altro", "Basic s3greto", "Bearer"):
            extra = {"authorization": auth} if auth else {}
            r = httpx.post(f"{url}/mcp", json=body, headers={**headers, **extra})
            assert r.status_code == 401, auth
            assert r.json() == {"error": "Credenziale mancante o non valida."}
        ok = httpx.post(f"{url}/mcp", json=body, headers={**headers, "authorization": "Bearer s3greto"})
        assert ok.status_code != 401
        assert httpx.get(f"{url}/healthz").status_code == 200


def test_token_guards_every_route_but_healthz():
    with serve(build_app(fakes.FAKES, token="s3greto")) as url:
        for method, path in (("GET", "/mcp"), ("DELETE", "/mcp"), ("GET", "/qualunque"), ("POST", "/healthz2")):
            assert httpx.request(method, f"{url}{path}").status_code == 401, (method, path)
        assert httpx.delete(f"{url}/mcp", headers={"authorization": "Bearer s3greto"}).status_code != 401


async def test_token_lets_client_through():
    from mcp.client import Client
    from mcp.client.streamable_http import streamable_http_client

    with serve(build_app(fakes.FAKES, token="s3greto")) as url:
        async with httpx.AsyncClient(headers={"authorization": "Bearer s3greto"}) as http:
            async with Client(streamable_http_client(f"{url}/mcp", http_client=http), cache=None) as client:
                assert {t.name for t in (await client.list_tools()).tools} == {"alfa", "beta"}


def test_warning_without_token_and_token_never_logged(caplog):
    caplog.set_level(logging.INFO)
    with TestClient(build_app(fakes.FAKES)):
        pass
    assert sum("rete interna" in r.getMessage() for r in caplog.records) == 1
    caplog.clear()
    with TestClient(build_app(fakes.FAKES, token="s3greto")) as client:
        client.get("/mcp", headers={"authorization": "Bearer sbagliato"})
    assert "rete interna" not in caplog.text
    assert "s3greto" not in caplog.text and "sbagliato" not in caplog.text


NONCONFORMING = [
    ("senza_source", "gamma: il metadato «source» deve essere «gamma»"),
    ("source_diverso", "gamma: il metadato «source» deve essere «gamma»"),
    ("senza_accepts_urls", "gamma: manca il metadato «accepts_urls» (vero o falso)"),
    ("senza_libraries", "gamma: manca il metadato «libraries»"),
    ("schema_piatto", "gamma: lo schema non è un'alternativa di operazioni (da 1 a 3)"),
    ("quattro_operazioni", "gamma: lo schema non è un'alternativa di operazioni (da 1 a 3)"),
    ("url_non_dichiarato", "gamma: accetta indirizzi (feed_url) ma dichiara accepts_urls falso"),
    ("senza_temi", f"gamma: {TEMI_MESSAGE}"),
    ("tema_sconosciuto", f"gamma: {TEMI_MESSAGE}"),
]


@pytest.mark.parametrize("fake, message", NONCONFORMING)
async def test_check_tools_messages(fake, message):
    server = ToolRegistry()
    fakes.add_nonconforming(server, fake)
    assert await check_tools(server, ["gamma"]) == [message]


async def test_check_tools_accepts_conforming_tools():
    server = ToolRegistry()
    for register in fakes.FAKES.values():
        register(server, AsyncExitStack())
    assert await check_tools(server, ["alfa", "beta"]) == []


async def test_unregistered_tool():
    server = ToolRegistry()
    fakes.add_nonconforming(server, "extra_meta")
    assert await check_tools(server, ["delta", "gamma"]) == ["delta: strumento non registrato"]


async def test_extra_meta_keys_are_allowed():
    server = ToolRegistry()
    fakes.add_nonconforming(server, "extra_meta")
    assert await check_tools(server, ["gamma"]) == []


async def test_errors_come_in_tool_name_order():
    server = ToolRegistry()
    assert await check_tools(server, ["b", "a"]) == ["a: strumento non registrato",
                                                     "b: strumento non registrato"]


def test_nonconforming_tools_stop_startup():
    app = build_app({"gamma": fakes.register_gamma_senza_accepts_urls})
    with pytest.raises(RuntimeError) as info:
        with TestClient(app):
            pass
    message = str(info.value)
    assert message.startswith("Strumenti non conformi: ")
    assert "gamma: manca il metadato «accepts_urls» (vero o falso)" in message


def test_stack_closes_on_shutdown():
    with TestClient(build_app(fakes.FAKES)):
        assert fakes.closed == []
    assert fakes.closed == ["beta"]


def test_stack_closes_when_check_fails():
    def with_resource(server, stack):
        stack.push_async_callback(_close_marker)
        fakes.register_gamma_senza_accepts_urls(server, stack)

    async def _close_marker():
        fakes.closed.append("gamma")

    with pytest.raises(RuntimeError):
        with TestClient(build_app({"gamma": with_resource})):
            pass
    assert fakes.closed == ["gamma"]


def test_load_registrars_imports_register_tools(tmp_path, monkeypatch):
    (tmp_path / "modulo_ok.py").write_text("def register_tools(server, stack):\n    pass\n")
    (tmp_path / "modulo_vuoto.py").write_text("x = 1\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    registrars = load_registrars({"ok": "modulo_ok"})
    assert list(registrars) == ["ok"] and callable(registrars["ok"])
    with pytest.raises(ImportError, match="modulo_vuoto"):
        load_registrars({"vuoto": "modulo_vuoto"})


def _keys(node):
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "properties" and isinstance(value, dict):
                for sub in value.values():
                    yield from _keys(sub)
            else:
                yield key
                yield from _keys(value)
    elif isinstance(node, list):
        for item in node:
            yield from _keys(item)


async def test_published_schemas_are_flat_and_tools_are_read_only(base):
    for tool in await list_tools(f"{base}/mcp"):
        assert not {"oneOf", "anyOf", "allOf", "$ref", "$defs"} & set(_keys(tool.input_schema))
        assert tool.input_schema["properties"]["operazione"]["enum"]
        assert tool.annotations.read_only_hint is True and tool.annotations.open_world_hint is True


async def test_internal_address_is_refused_through_the_wire(base):
    result = await call(f"{base}/mcp", "beta", {"operazione": "leggi", "portale": "http://169.254.169.254/"})
    assert result.is_error
    assert "rete interna" in result.content[0].text


async def test_unknown_tool_is_an_error_result(base):
    result = await call(f"{base}/mcp", "sconosciuto", {})
    assert result.is_error
