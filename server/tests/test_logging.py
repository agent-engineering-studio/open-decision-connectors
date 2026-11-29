"""I log non portano mai gli argomenti di chi chiama, nemmeno quelli scritti dalle librerie."""

from __future__ import annotations

import logging

import httpx
import pytest
from opendata_sdmx.client import SdmxClient, SdmxError

from od_connectors_server import main

SENTINEL = "SECRETFLOW_ARG"


@pytest.fixture
def redacting():
    previous = logging.getLogRecordFactory()
    main.configure_logging()
    yield
    logging.setLogRecordFactory(previous)


@pytest.mark.parametrize("level", [logging.INFO, logging.DEBUG])
def test_library_records_lose_text_args_and_exception(redacting, caplog, level):
    caplog.set_level(level)
    for name in ("istat-mcp.sdmx", "opendata_osm.zones", "httpx", "opendata_pug.client"):
        log = logging.getLogger(name)
        log.warning("404 on https://x.it/%s", SENTINEL)
        log.info("lat=%s", SENTINEL)
        log.debug("GET %s", SENTINEL)
        try:
            raise ValueError(f"boom {SENTINEL}")
        except ValueError:
            log.error("fallito %s", SENTINEL, exc_info=True)
            log.exception("fallito %s", SENTINEL)
    assert caplog.records
    assert SENTINEL not in caplog.text
    assert all(SENTINEL not in r.getMessage() and not r.exc_info for r in caplog.records)
    assert "errore=ValueError" in caplog.text


def test_own_records_stay_intact(redacting, caplog):
    caplog.set_level(logging.INFO)
    logging.getLogger("od_connectors_toolkit").warning("Fonte non raggiungibile: strumento=%s", "statistiche")
    assert "strumento=statistiche" in caplog.text


@pytest.mark.parametrize("level", [logging.INFO, logging.DEBUG])
async def test_sdmx_404_path_with_the_real_library(redacting, caplog, level):
    caplog.set_level(level)
    transport = httpx.MockTransport(lambda request: httpx.Response(404, text=f"nope {SENTINEL}"))
    async with SdmxClient(base_url="https://sdmx.esempio.it/rest",
                          client=httpx.AsyncClient(transport=transport)) as client:
        with pytest.raises(SdmxError):
            await client.get_json(f"data/{SENTINEL}/A.B")
    assert caplog.records
    assert SENTINEL not in caplog.text
