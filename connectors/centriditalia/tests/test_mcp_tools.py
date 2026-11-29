"""Lo strumento ``centriditalia``: il client è sostituito, niente rete e niente mirror."""

from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack

import pytest
from od_connectors_toolkit import ToolRegistry

from opendata_centriditalia import CentriDItaliaClient, CentriDItaliaError, mcp_tools

CSV = "https://centriditalia.s3.example/centri.csv"
ROW = {"centro_id": "189440", "centro_denominazione": "BASILIADE", "capienza": 60, "presenze_giornaliere": 40}


def envelope(results=None, **extra):
    return {"results": results if results is not None else [ROW], "count": 1, "source_url": CSV,
            "licenza": "CC-BY 4.0", "refreshed_at": "1764000000.0", **extra}


@pytest.fixture(autouse=True)
def fresh_mirror(monkeypatch):
    """Di norma il mirror c'è ed è fresco; i test del primo avvio lo cambiano."""
    monkeypatch.setattr(CentriDItaliaClient, "mirror_state", lambda self: "fresh")
    monkeypatch.setattr(mcp_tools, "_warmup", mcp_tools._Warmup())


@pytest.fixture
def registry():
    reg = ToolRegistry()
    mcp_tools.register_tools(reg, AsyncExitStack())
    return reg


async def call(registry, **arguments):
    return await registry.call_tool("centriditalia", arguments)


def text(result) -> str:
    return result.content[0].text


def test_registration_metadata(registry):
    (tool,) = registry.list_tools()
    assert tool.name == "centriditalia"
    assert tool.meta == {"source": "centriditalia", "libraries": ["opendata-centriditalia"],
                         "accepts_urls": False, "temi": ["popolazione"]}
    assert tool.input_schema["properties"]["operazione"]["enum"] == ["cerca", "dettaglio", "accoglienza"]


@pytest.mark.parametrize("codice, livello, argomento", [
    ("072006", "comune", "comune_codice_istat"),
    ("072", "provincia", "provincia_cm_codice_istat"),
    ("16", "regione", "regione_codice_istat"),
])
async def test_centriditalia_codice_picks_the_level(monkeypatch, registry, codice, livello, argomento):
    seen = {}

    async def search_centri(self, **kwargs):
        seen.update(kwargs)
        return envelope(has_more=True)

    monkeypatch.setattr(CentriDItaliaClient, "search_centri", search_centri)
    result = await call(registry, operazione="cerca", codice_istat=codice, limit=7)
    assert not result.is_error, text(result)
    assert seen == {argomento: codice, "limit": 7}
    data = result.structured_content
    assert data["livello"] == livello and data["ha_altri"] is True
    assert data["risultati"] == [ROW] and data["conteggio"] == 1
    assert data["source_label"] == "Centri d'Italia (openpolis)"
    assert data["source_url"] == CSV and data["measured_at"] is None
    assert data["licenza"] == "CC-BY 4.0"


async def test_centriditalia_cerca_default_limit(monkeypatch, registry):
    seen = {}

    async def search_centri(self, **kwargs):
        seen.update(kwargs)
        return envelope()

    monkeypatch.setattr(CentriDItaliaClient, "search_centri", search_centri)
    await call(registry, operazione="cerca", codice_istat="072006")
    assert seen["limit"] == 20


async def test_centriditalia_dettaglio(monkeypatch, registry):
    async def get_centro(self, centro_id):
        assert centro_id == "189440"
        return envelope(centro_id=centro_id)

    monkeypatch.setattr(CentriDItaliaClient, "get_centro", get_centro)
    result = await call(registry, operazione="dettaglio", centro_id=189440)
    assert not result.is_error, text(result)
    data = result.structured_content
    assert data["osservazioni"] == [ROW] and data["centro_id"] == "189440"
    assert data["source_label"] == "Centri d'Italia (openpolis)" and data["source_url"] == CSV


async def test_centriditalia_dettaglio_unknown_centre(monkeypatch, registry):
    async def get_centro(self, centro_id):
        return envelope(results=[])

    monkeypatch.setattr(CentriDItaliaClient, "get_centro", get_centro)
    result = await call(registry, operazione="dettaglio", centro_id="999")
    assert result.is_error and text(result).startswith("Centro non trovato")


async def test_centriditalia_accoglienza(monkeypatch, registry):
    seen = {}

    async def territorio_aggregate(self, **kwargs):
        seen.update(kwargs)
        return envelope(results=[], aggregato={"centri": 3, "capienza_totale": 120})

    monkeypatch.setattr(CentriDItaliaClient, "territorio_aggregate", territorio_aggregate)
    result = await call(registry, operazione="accoglienza", codice_istat="072")
    assert not result.is_error, text(result)
    assert seen == {"provincia_cm_codice_istat": "072"}
    data = result.structured_content
    assert data["aggregato"] == {"centri": 3, "capienza_totale": 120} and data["livello"] == "provincia"
    assert data["source_label"] == "Centri d'Italia (openpolis)" and data["measured_at"] is None


@pytest.mark.parametrize("arguments, field", [
    ({"operazione": "cerca", "codice_istat": "7"}, "codice_istat"),
    ({"operazione": "cerca", "codice_istat": "072006", "limit": 51}, "limit"),
    ({"operazione": "cerca", "codice_istat": "072006", "limit": True}, "limit"),
    ({"operazione": "dettaglio", "centro_id": "a b"}, "centro_id"),
    ({"operazione": "dettaglio", "centro_id": "'; DROP"}, "centro_id"),
    ({"operazione": "accoglienza", "codice_istat": "abcdef"}, "codice_istat"),
])
async def test_centriditalia_rejects_bad_parameters(registry, arguments, field):
    result = await call(registry, **arguments)
    assert result.is_error and f"«{field}»" in text(result)


async def test_centriditalia_source_failure_is_fixed(monkeypatch, registry):
    async def search_centri(self, **kwargs):
        raise CentriDItaliaError("HTTP 500 scaricando https://secret.example/x.csv")

    monkeypatch.setattr(CentriDItaliaClient, "search_centri", search_centri)
    result = await call(registry, operazione="cerca", codice_istat="072006")
    assert result.is_error and text(result) == "Centri d'Italia non ha risposto in modo utilizzabile."


@pytest.fixture
def refreshes(monkeypatch):
    """Registra i tentativi di scaricare il mirror (senza rete)."""
    calls = []

    async def ensure_ready(self, *, force=False):
        calls.append(force)
        return {}

    monkeypatch.setattr(CentriDItaliaClient, "ensure_ready", ensure_ready)
    return calls


@pytest.mark.parametrize("arguments", [
    {"operazione": "cerca", "codice_istat": "072006"},
    {"operazione": "dettaglio", "centro_id": "189440"},
    {"operazione": "accoglienza", "codice_istat": "072006"},
])
async def test_cold_start_answers_preparing_and_warms_in_the_background(monkeypatch, registry, refreshes,
                                                                        arguments):
    monkeypatch.setattr(CentriDItaliaClient, "mirror_state", lambda self: "missing")

    async def query(self, **kwargs):
        raise AssertionError("senza mirror non si interroga nulla")

    monkeypatch.setattr(CentriDItaliaClient, "search_centri", query)
    result = await call(registry, **arguments)
    assert result.is_error and text(result) == "Dati in preparazione, riprova tra poco."
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert refreshes == [False]  # il lavoro è partito, in background


async def test_cold_start_does_not_start_two_downloads(monkeypatch, registry):
    monkeypatch.setattr(CentriDItaliaClient, "mirror_state", lambda self: "missing")
    release = asyncio.Event()
    started = []

    async def ensure_ready(self, *, force=False):
        started.append(1)
        await release.wait()

    monkeypatch.setattr(CentriDItaliaClient, "ensure_ready", ensure_ready)
    for _ in range(3):
        result = await call(registry, operazione="cerca", codice_istat="072006")
        assert result.is_error and "in preparazione" in text(result)
    await asyncio.sleep(0)
    assert started == [1]
    release.set()
    await mcp_tools._warmup.task


async def test_stale_mirror_is_served_while_it_refreshes(monkeypatch, registry, refreshes):
    monkeypatch.setattr(CentriDItaliaClient, "mirror_state", lambda self: "stale")

    async def search_centri(self, **kwargs):
        return envelope()

    monkeypatch.setattr(CentriDItaliaClient, "search_centri", search_centri)
    result = await call(registry, operazione="cerca", codice_istat="072006")
    assert not result.is_error and result.structured_content["conteggio"] == 1
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert refreshes == [False]


async def test_fresh_mirror_starts_no_download(registry, refreshes, monkeypatch):
    async def search_centri(self, **kwargs):
        return envelope()

    monkeypatch.setattr(CentriDItaliaClient, "search_centri", search_centri)
    assert not (await call(registry, operazione="cerca", codice_istat="072006")).is_error
    await asyncio.sleep(0)
    assert refreshes == []


async def test_failed_warmup_is_not_retried_at_every_call(monkeypatch, registry):
    monkeypatch.setattr(CentriDItaliaClient, "mirror_state", lambda self: "missing")
    attempts = []

    async def ensure_ready(self, *, force=False):
        attempts.append(1)
        raise CentriDItaliaError("segreto")

    monkeypatch.setattr(CentriDItaliaClient, "ensure_ready", ensure_ready)
    await call(registry, operazione="cerca", codice_istat="072006")
    await mcp_tools._warmup.task
    for _ in range(3):
        result = await call(registry, operazione="cerca", codice_istat="072006")
        # dopo un rinnovo fallito non si resta «in preparazione» per sempre: la fonte è non disponibile
        assert result.is_error and text(result) == "Dati non disponibili: la fonte non risponde."
        assert "segreto" not in text(result)
    await asyncio.sleep(0)
    assert attempts == [1]  # dopo un fallimento si aspetta prima di riprovare


async def test_failed_warmup_is_retried_after_the_pause_with_growing_backoff(monkeypatch, registry):
    monkeypatch.setattr(CentriDItaliaClient, "mirror_state", lambda self: "missing")
    attempts = []

    async def ensure_ready(self, *, force=False):
        attempts.append(1)
        raise CentriDItaliaError("giu")

    monkeypatch.setattr(CentriDItaliaClient, "ensure_ready", ensure_ready)
    clock = [1000.0]
    monkeypatch.setattr(mcp_tools.time, "monotonic", lambda: clock[0])
    pauses = []
    for _ in range(3):
        await call(registry, operazione="cerca", codice_istat="072006")
        await mcp_tools._warmup.task
        pauses.append(mcp_tools._warmup.retry_at - clock[0])
        clock[0] = mcp_tools._warmup.retry_at + 1  # passata la pausa, la chiamata dopo riprova
    assert len(attempts) == 3 and pauses[0] == mcp_tools.RETRY_SECONDS
    assert pauses[1] == 2 * pauses[0] and pauses[2] > pauses[1]
    assert max(pauses) <= mcp_tools.MAX_RETRY_SECONDS


async def test_success_after_a_failure_clears_the_unavailable_state(monkeypatch, registry):
    monkeypatch.setattr(CentriDItaliaClient, "mirror_state", lambda self: "missing")
    outcomes = [CentriDItaliaError("giu"), None]

    async def ensure_ready(self, *, force=False):
        if (outcome := outcomes.pop(0)) is not None:
            raise outcome

    monkeypatch.setattr(CentriDItaliaClient, "ensure_ready", ensure_ready)
    await call(registry, operazione="cerca", codice_istat="072006")
    await mcp_tools._warmup.task
    assert mcp_tools._warmup.failures == 1
    mcp_tools._warmup.retry_at = 0.0
    monkeypatch.setattr(CentriDItaliaClient, "mirror_state", lambda self: "fresh")
    mcp_tools._warmup.kick()
    await mcp_tools._warmup.task
    assert mcp_tools._warmup.failures == 0


async def test_startup_hook_starts_the_warmup(monkeypatch, refreshes):
    monkeypatch.setattr(CentriDItaliaClient, "mirror_state", lambda self: "missing")
    reg = ToolRegistry()
    mcp_tools.register_tools(reg, AsyncExitStack())
    (hook,) = reg.startup_hooks()
    running = asyncio.ensure_future(hook())  # come fa il server: in background
    await asyncio.sleep(0)
    await mcp_tools._warmup.task
    assert refreshes == [False]
    running.cancel()
    await asyncio.gather(running, return_exceptions=True)


async def test_the_startup_hook_owns_the_download_and_shutdown_stops_it(monkeypatch):
    monkeypatch.setattr(CentriDItaliaClient, "mirror_state", lambda self: "missing")
    release = asyncio.Event()

    async def ensure_ready(self, *, force=False):
        await release.wait()

    monkeypatch.setattr(CentriDItaliaClient, "ensure_ready", ensure_ready)
    reg = ToolRegistry()
    mcp_tools.register_tools(reg, AsyncExitStack())
    (hook,) = reg.startup_hooks()
    running = asyncio.ensure_future(hook())
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    download = mcp_tools._warmup.task
    assert download is not None and not download.done()
    running.cancel()  # lo spegnimento del server
    await asyncio.gather(running, return_exceptions=True)
    assert download.cancelled()
    assert not [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]


async def test_shutdown_also_stops_a_refresh_started_by_a_call(monkeypatch):
    reg = ToolRegistry()
    mcp_tools.register_tools(reg, AsyncExitStack())
    (hook,) = reg.startup_hooks()
    running = asyncio.ensure_future(hook())  # mirror fresco: all'avvio non scarica nulla
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    release = asyncio.Event()

    async def ensure_ready(self, *, force=False):
        await release.wait()

    monkeypatch.setattr(CentriDItaliaClient, "ensure_ready", ensure_ready)
    monkeypatch.setattr(CentriDItaliaClient, "mirror_state", lambda self: "stale")

    async def search_centri(self, **kwargs):
        return envelope()

    monkeypatch.setattr(CentriDItaliaClient, "search_centri", search_centri)
    assert not (await call(reg, operazione="cerca", codice_istat="072006")).is_error
    await asyncio.sleep(0)
    refresh = mcp_tools._warmup.task
    assert refresh is not None and not refresh.done()
    running.cancel()
    await asyncio.gather(running, return_exceptions=True)
    assert refresh.cancelled()
    assert not [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
