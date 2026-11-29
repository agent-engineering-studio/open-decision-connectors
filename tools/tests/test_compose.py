import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((ROOT / "compose.yaml").read_text())
SERVICE = COMPOSE["services"]["od-connectors"]


def test_compose_publishes_no_port():
    assert "ports" not in SERVICE and SERVICE["expose"] == ["8080"]


def test_compose_limits_memory_and_persists_state_on_a_named_volume():
    assert "mem_limit" in SERVICE and re.fullmatch(r"\$\{[A-Z_]+:-\d+[mg]\}", str(SERVICE["mem_limit"]))
    assert "od-connectors-data:/data" in SERVICE["volumes"]
    env = SERVICE["environment"]
    assert env["CENTRIDITALIA_DB_PATH"].startswith("/data/") and env["SDMX_PERSISTENT_CACHE_DIR"].startswith("/data/")
    assert "od-connectors-data" in yaml.safe_load((ROOT / "compose.yaml").read_text())["volumes"]


def test_compose_passes_only_variables_without_a_library_default():
    """Un `${X:-}` passa una stringa vuota: per i valori che hanno un predefinito nelle librerie si lascia fare a loro
    (il comportamento con l'ambiente vuoto lo prova `server/tests/test_environment.py`)."""
    env = SERVICE["environment"]
    assert set(env) == {"CENTRIDITALIA_DB_PATH", "SDMX_PERSISTENT_CACHE_DIR", "OD_CONNECTORS_TOKEN",
                        "OD_CONNECTORS_MAX_CONNECTIONS", "SEARXNG_BASE_URL"}
    for key in ("OD_CONNECTORS_TOKEN", "OD_CONNECTORS_MAX_CONNECTIONS", "SEARXNG_BASE_URL"):
        assert env[key] == f"${{{key}:-}}", key
    assert "OPENCOESIONE_DB_URL" not in env  # nessun codice la legge


def test_compose_network_is_owned_by_the_situation_room():
    assert SERVICE["networks"] == ["situation-room"]
    assert COMPOSE["networks"]["situation-room"] == {"external": True}


def test_compose_drops_capabilities():
    assert SERVICE["cap_drop"] == ["ALL"] and "no-new-privileges:true" in SERVICE["security_opt"]


def test_compose_uses_the_published_image():
    import tomllib

    version = tomllib.loads((ROOT / "server" / "pyproject.toml").read_text())["project"]["version"]
    assert SERVICE["image"] == f"${{OD_CONNECTORS_IMAGE:-ghcr.io/agent-engineering-studio/od-connectors:{version}}}"
    assert SERVICE["build"] == "."


def test_compose_does_not_replace_a_local_build_with_a_pull():
    assert SERVICE["pull_policy"] == "missing" and SERVICE["build"] == "."
