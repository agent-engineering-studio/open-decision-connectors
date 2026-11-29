"""Unit tests for the SDMX client using pytest-httpx to stub the upstream SDMX endpoint."""

from __future__ import annotations

import pytest
from pytest_httpx import HTTPXMock

from opendata_sdmx.client import SdmxClient, SdmxError, data_path, df_ref


def test_df_ref_is_percent_encoded() -> None:
    assert df_ref("IT1", "101_12", "1.0") == "IT1/101_12/1.0"


def test_data_path_defaults_to_all() -> None:
    assert data_path("101_12") == "data/101_12/all"
    assert data_path("101_12", "ITH5..Y_GE65") == "data/101_12/ITH5..Y_GE65"


async def test_get_json_happy_path(httpx_mock: HTTPXMock) -> None:
    base = "https://esploradati.istat.it/SDMXWS/rest"
    httpx_mock.add_response(
        url=f"{base}/dataflow",
        json={"data": {"dataflows": []}},
    )
    async with SdmxClient(base_url=base) as c:
        payload = await c.get_json("dataflow", cache=False)
    assert payload == {"data": {"dataflows": []}}


async def test_get_json_raises_on_http_error(httpx_mock: HTTPXMock) -> None:
    base = "https://esploradati.istat.it/SDMXWS/rest"
    httpx_mock.add_response(url=f"{base}/dataflow", status_code=503, text="boom")
    async with SdmxClient(base_url=base) as c:
        with pytest.raises(SdmxError):
            await c.get_json("dataflow", cache=False)


async def test_circuit_breaker_fails_fast_after_transport_errors(httpx_mock: HTTPXMock) -> None:
    """Visto live: esploradati appende fino al timeout quando l'IP è rate-limitato.
    Dopo N transport error consecutivi il client va in fail-fast (cooldown)."""
    import httpx as _httpx

    from opendata_sdmx import client as sdmx_mod

    base = "https://esploradati.istat.it/SDMXWS/rest"
    SdmxClient._circuit.clear()
    httpx_mock.add_exception(_httpx.ReadTimeout("hang"), is_reusable=True)
    try:
        async with SdmxClient(base_url=base) as c:
            for _ in range(sdmx_mod.CIRCUIT_THRESHOLD):
                with pytest.raises(SdmxError, match="Transport error"):
                    await c.get_json("dataflow/IT1", cache=False)
            # Circuito aperto: errore IMMEDIATO e actionable, niente richiesta.
            with pytest.raises(SdmxError, match="cooldown"):
                await c.get_json("dataflow/IT1", cache=False)
    finally:
        SdmxClient._circuit.clear()


# --- TLS e cache su disco ---------------------------------------------------------------------------------


@pytest.mark.parametrize("raw", ["false", "FALSE", "0", "no", "No", "off", " false "])
def test_verify_ssl_is_off_only_for_explicit_false_values(raw: str) -> None:
    from opendata_sdmx.client import _verify_ssl

    assert _verify_ssl(raw) is False


@pytest.mark.parametrize("raw", [None, "", "true", "1", "yes", "on", "maybe", "fasle", "f"])
def test_verify_ssl_is_on_for_anything_else(raw) -> None:
    from opendata_sdmx.client import _verify_ssl

    assert _verify_ssl(raw) is True


def test_verify_ssl_is_on_by_default_in_a_clean_environment() -> None:
    import os
    import subprocess
    import sys

    env = {k: v for k, v in os.environ.items() if k not in {"ISTAT_VERIFY_SSL", "SDMX_PERSISTENT_CACHE_DIR"}}
    code = "import opendata_sdmx.client as c; print(c.VERIFY_SSL, c.PERSISTENT_CACHE_DIR)"
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True)
    verify, cache_dir = out.stdout.split(maxsplit=1)
    assert verify == "True"
    assert not cache_dir.strip().startswith("/var/cache")


def test_opt_out_is_explicit() -> None:
    import os
    import subprocess
    import sys

    env = {**os.environ, "ISTAT_VERIFY_SSL": "false"}
    out = subprocess.run([sys.executable, "-c", "import opendata_sdmx.client as c; print(c.VERIFY_SSL)"],
                         env=env, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"


@pytest.mark.parametrize("verify", [True, False])
def test_new_http_client_uses_the_configured_verification(monkeypatch, verify: bool) -> None:
    import httpx

    from opendata_sdmx import client as sdmx_client

    seen = {}
    real = httpx.AsyncClient

    def fake(**kwargs):
        seen.update(kwargs)
        return real(**kwargs)

    monkeypatch.setattr(sdmx_client, "VERIFY_SSL", verify)
    monkeypatch.setattr(sdmx_client.httpx, "AsyncClient", fake)
    SdmxClient.new_http_client()
    assert seen["verify"] is verify and seen["max_redirects"] == 3


def test_default_cache_dir_is_under_the_user_cache(monkeypatch, tmp_path) -> None:
    from opendata_sdmx.client import _default_cache_dir

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    assert _default_cache_dir() == str(tmp_path / "opendata-sdmx")
    monkeypatch.delenv("XDG_CACHE_HOME")
    monkeypatch.setenv("HOME", str(tmp_path))
    assert _default_cache_dir() == str(tmp_path / ".cache" / "opendata-sdmx")


async def test_provided_client_is_used_and_not_closed(httpx_mock: HTTPXMock) -> None:
    import httpx

    base = "https://esploradati.istat.it/SDMXWS/rest"
    httpx_mock.add_response(url=f"{base}/dataflow", json={"ok": 1})
    http = httpx.AsyncClient()
    async with SdmxClient(base_url=base, client=http) as c:
        assert await c.get_json("dataflow", cache=False) == {"ok": 1}
    assert not http.is_closed
    await http.aclose()
