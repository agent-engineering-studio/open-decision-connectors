"""Le variabili d'ambiente vuote non devono cancellare i valori predefiniti delle librerie."""

import subprocess
import sys

from od_connectors_server.environment import KEEP_EMPTY, drop_empty_env


def test_drops_empty_and_blank_values_only():
    env = {"A": "", "B": "  ", "C": "x", "D": " y "}
    drop_empty_env(env)
    assert env == {"C": "x", "D": " y "}


def test_keeps_the_variables_where_empty_means_something():
    assert KEEP_EMPTY == {"SDMX_PERSISTENT_CACHE_DIR"}  # vuoto = cache su disco spenta
    env = {"SDMX_PERSISTENT_CACHE_DIR": "", "CKAN_DEFAULT_BASE_URL": ""}
    drop_empty_env(env)
    assert env == {"SDMX_PERSISTENT_CACHE_DIR": ""}


def test_libraries_keep_their_defaults_when_the_environment_is_empty():
    """Comportamento vero: ambiente vuoto (come lo produceva il compose) -> `main` toglie le variabili -> default."""
    code = (
        "from od_connectors_server.environment import drop_empty_env; drop_empty_env();"
        "import opendata_ckan.client as c, opendata_sdmx.client as s, opendata_osm.settings as o, opendata_osm.client as oc;"
        "print(c.DEFAULT_BASE_URL); print(s.DEFAULT_BASE_URL); print(o.osm_settings.OVERPASS_URL);"
        "print(len(oc.OVERPASS_FALLBACK_URLS))")
    env = {"PATH": "", "CKAN_DEFAULT_BASE_URL": "", "ISTAT_SDMX_BASE_URL": "", "OVERPASS_URL": "",
           "OVERPASS_FALLBACK_URLS": ""}
    out = subprocess.run([sys.executable, "-I", "-c", code], env=env, capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    ckan, istat, overpass, mirrors = out.stdout.split()
    assert ckan.startswith("https://") and istat.startswith("https://") and overpass.startswith("https://")
    assert int(mirrors) >= 1


def test_main_drops_empty_variables_before_loading_the_libraries(monkeypatch):
    from od_connectors_server import main as main_module

    seen = {}
    monkeypatch.setenv("CKAN_DEFAULT_BASE_URL", "")
    monkeypatch.setattr(main_module, "load_registrars", lambda: seen.setdefault(
        "ckan", __import__("os").environ.get("CKAN_DEFAULT_BASE_URL", "assente")) and {})
    monkeypatch.setattr(main_module, "build_app", lambda *a, **k: None)
    monkeypatch.setattr(main_module.uvicorn, "run", lambda *a, **k: None)
    main_module.main()
    assert seen["ckan"] == "assente"
