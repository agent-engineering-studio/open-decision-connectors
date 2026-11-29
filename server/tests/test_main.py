"""Il comando vero, in un processo a parte: avvio rifiutato e chiusura con SIGTERM."""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import time

import httpx

SCRIPT = (
    "import sys; sys.path.insert(0, {tests!r});"
    "from od_connectors_server import registry; registry.TOOL_MODULES.clear(); registry.TOOL_MODULES.update({modules});"
    "from od_connectors_server.main import main; main()"
)
TESTS = os.path.dirname(__file__)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _run(modules: dict[str, str], port: int) -> subprocess.Popen:
    env = {**os.environ, "OD_CONNECTORS_HOST": "127.0.0.1", "OD_CONNECTORS_PORT": str(port)}
    return subprocess.Popen(
        [sys.executable, "-c", SCRIPT.format(tests=TESTS, modules=modules)],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )


def test_nonconforming_tool_exits_non_zero(tmp_path):
    (tmp_path / "fake_gamma.py").write_text(
        "from fakes import register_gamma_senza_accepts_urls as register_tools\n")
    port = _free_port()
    process = subprocess.Popen(
        [sys.executable, "-c", SCRIPT.format(tests=TESTS, modules={"gamma": "fake_gamma"})],
        env={**os.environ, "PYTHONPATH": str(tmp_path), "OD_CONNECTORS_HOST": "127.0.0.1", "OD_CONNECTORS_PORT": str(port)},
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    output, _ = process.communicate(timeout=30)
    assert process.returncode != 0
    assert "gamma: manca il metadato «accepts_urls» (vero o falso)" in output


def test_sigterm_shuts_down_cleanly():
    port = _free_port()
    process = _run({}, port)
    try:
        deadline = time.monotonic() + 15
        while True:
            try:
                assert httpx.get(f"http://127.0.0.1:{port}/healthz").status_code == 200
                break
            except httpx.TransportError:
                assert time.monotonic() < deadline and process.poll() is None
                time.sleep(0.1)
        process.send_signal(signal.SIGTERM)
        code = process.wait(timeout=15)
        output = process.stdout.read()
        # uvicorn, finita la chiusura ordinata, rilancia il segnale: 0 o morte per SIGTERM sono entrambi normali
        assert code in (0, -signal.SIGTERM)
        assert "Application shutdown complete" in output
    finally:
        if process.poll() is None:
            process.kill()
        process.stdout.close()


def test_invalid_max_connections_exits_with_a_clear_message():
    env = {**os.environ, "OD_CONNECTORS_MAX_CONNECTIONS": "1"}
    out = subprocess.run([sys.executable, "-c", "from od_connectors_server.main import main; main()"],
                         env=env, capture_output=True, text=True, timeout=30)
    assert out.returncode != 0 and "Traceback" not in out.stderr
    assert "OD_CONNECTORS_MAX_CONNECTIONS deve essere almeno 2" in out.stderr
