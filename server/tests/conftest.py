from __future__ import annotations

import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from mcp.client import Client
from mcp.client.streamable_http import streamable_http_client
from starlette.applications import Starlette

sys.path.insert(0, str(Path(__file__).parent))  # il pytest della radice usa --import-mode=importlib

import fakes  # noqa: E402


@contextmanager
def serve(app: Starlette) -> Iterator[str]:
    """Avvia uvicorn su 127.0.0.1:0 in un thread; restituisce l'indirizzo di base."""
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if time.monotonic() > deadline:
            server.should_exit = True
            raise RuntimeError("Il server di prova non è partito.")
        time.sleep(0.02)
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(5)


async def list_tools(url: str) -> list[Any]:
    async with Client(streamable_http_client(url), cache=None) as client:
        return (await client.list_tools()).tools


async def call(url: str, tool: str, args: dict[str, Any]) -> Any:
    async with Client(streamable_http_client(url), cache=None) as client:
        return await client.call_tool(tool, args)


@pytest.fixture(autouse=True)
def _reset_closed():
    fakes.closed.clear()
