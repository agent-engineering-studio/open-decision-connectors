"""Il registro vero: i 17 strumenti, i loro temi, gli schemi piatti. Nessuna chiamata alle fonti."""

from __future__ import annotations

import asyncio
import csv
import subprocess
import sys
from collections import defaultdict
from contextlib import AsyncExitStack
from pathlib import Path

import httpx
import pytest
from conftest import list_tools, serve
from od_connectors_toolkit import MAX_OPERATIONS, TEMI, ToolRegistry, assert_flat_schema

from od_connectors_server.app import build_app, check_tools
from od_connectors_server.registry import TEMI_ATTESI, TOOL_MODULES, load_registrars

ROOT = Path(__file__).resolve().parents[2]
FORBIDDEN = ("oneOf", "anyOf", "allOf", "$ref", "$defs")


@pytest.fixture(scope="module")
def base():
    with serve(build_app(load_registrars())) as url:
        yield url


@pytest.fixture(scope="module")
def tools(base):
    return {t.name: t for t in asyncio.run(list_tools(f"{base}/mcp"))}


def _walk(node):
    if isinstance(node, dict):
        for key, value in node.items():
            yield key
            yield from _walk(value)
    elif isinstance(node, list):
        for item in node:
            yield from _walk(item)


def test_popolazione_theme_includes_statistiche():
    assert TEMI_ATTESI["popolazione"] == {"statistiche", "census", "centriditalia", "wikidata"}
    assert "istat" not in TOOL_MODULES and "statistiche" in TOOL_MODULES


def test_registry_has_17_tools():
    assert len(TOOL_MODULES) == 17 and set(load_registrars()) == set(TOOL_MODULES)


async def test_every_registered_tool_is_conforming():
    registry = ToolRegistry()
    async with AsyncExitStack() as stack:
        for register in load_registrars().values():
            register(registry, stack)
        assert await check_tools(registry, TOOL_MODULES) == []
        assert {t.name for t in registry.list_tools()} == set(TOOL_MODULES)


async def test_every_tool_has_exactly_one_theme_from_the_closed_set(tools):
    assert len(tools) == 17
    for tool in tools.values():
        assert len(tool.meta["temi"]) == 1 and tool.meta["temi"][0] in TEMI


async def test_themes_are_exactly_the_spec_table(tools):
    found = defaultdict(set)
    for tool in tools.values():
        found[tool.meta["temi"][0]].add(tool.name)
    assert dict(found) == TEMI_ATTESI and set(TEMI_ATTESI) == set(TEMI)
    assert set().union(*TEMI_ATTESI.values()) == set(TOOL_MODULES)


async def test_meta_has_source_accepts_urls_and_temi(tools):
    for name, tool in tools.items():
        assert {"source", "libraries", "accepts_urls", "temi"} <= set(tool.meta), name
        assert tool.meta["source"] == name
        assert isinstance(tool.meta["accepts_urls"], bool)
        assert tool.meta["libraries"] and all(isinstance(x, str) for x in tool.meta["libraries"])


async def test_schemas_are_flat_everywhere(tools):
    for name, tool in tools.items():
        schema = tool.input_schema
        assert_flat_schema(schema)
        assert not [k for k in _walk(schema) if k in FORBIDDEN], name


async def test_every_tool_has_at_most_three_operations(tools):
    for name, tool in tools.items():
        schema = tool.input_schema
        operations = schema["properties"]["operazione"]["enum"]
        assert 1 <= len(operations) <= MAX_OPERATIONS, name


async def test_every_tool_is_read_only(tools):
    for name, tool in tools.items():
        assert tool.annotations is not None, name
        assert tool.annotations.read_only_hint is True, name
        assert not tool.annotations.destructive_hint, name


async def test_url_tools_are_exactly_these(tools):
    assert {n for n, t in tools.items() if t.meta["accepts_urls"]} == {"cataloghi", "gtfs", "web"}


async def test_server_does_not_filter(base):
    for kwargs in ({"headers": {"x-od-temi": "ambiente"}}, {"params": {"tema": "servizi"}}):
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        headers = {"accept": "application/json, text/event-stream", **kwargs.get("headers", {})}
        r = httpx.post(f"{base}/mcp", json=body, headers=headers, params=kwargs.get("params"))
        assert len(r.json()["result"]["tools"]) == 17


async def test_every_library_is_used_once(tools):
    with (ROOT / "tools" / "sources.tsv").open(newline="") as handle:
        distributions = {row["repo"] for row in csv.DictReader(handle, delimiter="\t")}
    used = [lib for t in tools.values() for lib in t.meta["libraries"]]
    assert set(used) == distributions and len(distributions) == 19
    # «pug» è costruito su ckan e osm e li dichiara: sono le uniche librerie in due strumenti
    assert {lib for lib in used if used.count(lib) > 1} == {"opendata-ckan", "opendata-osm"}
    assert {"opendata-ckan", "opendata-osm"} <= set(tools["pug"].meta["libraries"])


@pytest.mark.parametrize("module", sorted({m.removesuffix(".mcp_tools") for m in TOOL_MODULES.values()}
                                          | {"opendata_opendatasoft", "opendata_socrata"}))
def test_libraries_import_without_mcp(module):
    out = subprocess.run(
        [sys.executable, "-c",
         f"import sys, {module}; print('mcp' in sys.modules or 'od_connectors_toolkit' in sys.modules)"],
        capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"


def test_healthz_over_http_and_17_tools(base):
    assert httpx.get(f"{base}/healthz").json() == {"status": "ok"}
