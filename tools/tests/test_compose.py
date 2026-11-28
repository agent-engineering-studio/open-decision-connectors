import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
SERVICE = yaml.safe_load((ROOT / "compose.yaml").read_text())["services"]["od-connectors"]


def test_compose_publishes_no_port():
    assert "ports" not in SERVICE and SERVICE["expose"] == ["8080"]


def test_compose_limits_memory_and_persists_state_on_a_named_volume():
    assert "mem_limit" in SERVICE and re.fullmatch(r"\$\{[A-Z_]+:-\d+[mg]\}", str(SERVICE["mem_limit"]))
    assert "od-connectors-data:/data" in SERVICE["volumes"]
    env = SERVICE["environment"]
    assert env["CENTRIDITALIA_DB_PATH"].startswith("/data/") and env["SDMX_PERSISTENT_CACHE_DIR"].startswith("/data/")
    assert "od-connectors-data" in yaml.safe_load((ROOT / "compose.yaml").read_text())["volumes"]


def test_compose_passes_optional_variables_with_empty_defaults():
    env = SERVICE["environment"]
    assert env["OD_CONNECTORS_TOKEN"] == "${OD_CONNECTORS_TOKEN:-}"
    assert env["OD_CONNECTORS_MAX_CONNECTIONS"] == "${OD_CONNECTORS_MAX_CONNECTIONS:-}"
    for key in ("SEARXNG_BASE_URL", "OPENCOESIONE_DB_URL", "OVERPASS_URL", "OVERPASS_FALLBACK_URLS",
                "CKAN_DEFAULT_BASE_URL", "ISTAT_SDMX_BASE_URL"):
        assert env[key] == f"${{{key}:-}}", key
    assert SERVICE["networks"] == ["situation-room"]


def test_dockerfile_is_non_root_with_healthz_and_the_server_entrypoint():
    text = (ROOT / "Dockerfile").read_text()
    assert "USER app" in text and "/healthz" in text and 'CMD ["od-connectors"]' in text
    assert "build-essential" not in text and "gcc" not in text
