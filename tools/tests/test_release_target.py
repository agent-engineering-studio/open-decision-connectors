import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from release_target import release_target  # noqa: E402


@pytest.mark.parametrize("tag, expected", [
    ("opendata-ckan-v0.1.0", ("opendata-ckan", "connectors/ckan")),
    ("opendata-sin-sir-v0.1.0", ("opendata-sin-sir", "connectors/sin-sir")),
    ("od-connectors-toolkit-v0.1.0", ("od-connectors-toolkit", "packages/toolkit")),
])
def test_release_target(tag, expected):
    nome, cartella = release_target(tag, ROOT)
    assert (nome, cartella.as_posix()) == expected


@pytest.mark.parametrize("tag, message", [
    ("v0.1.0", "Tag non riconosciuto: v0.1.0"),
    ("nessuno-v1.0.0", "Nessun pacchetto si chiama nessuno"),
    ("od-connectors-server-v0.1.0", "Nessun pacchetto si chiama od-connectors-server"),
    ("opendata-meteo-v0.1.0", "Nessun pacchetto si chiama opendata-meteo"),
    ("opendata-ckan-v9.9.9", "Il tag opendata-ckan-v9.9.9 non corrisponde alla versione 0.1.0 di opendata-ckan"),
])
def test_release_target_rejects(tag, message):
    with pytest.raises(ValueError) as errore:
        release_target(tag, ROOT)
    assert str(errore.value) == message


def test_command_line_prints_or_fails():
    script = str(ROOT / "tools" / "release_target.py")
    ok = subprocess.run([sys.executable, script, "opendata-ckan-v0.1.0"], capture_output=True, text=True)
    assert (ok.returncode, ok.stdout.strip()) == (0, "opendata-ckan connectors/ckan")
    ko = subprocess.run([sys.executable, script, "v0.1.0"], capture_output=True, text=True)
    assert ko.returncode == 1 and ko.stderr.strip() == "Tag non riconosciuto: v0.1.0" and not ko.stdout


def test_release_target_refuses_image_tag():
    script = str(ROOT / "tools" / "release_target.py")
    ko = subprocess.run([sys.executable, script, "od-connectors-v0.1.0"], capture_output=True, text=True)
    assert ko.returncode != 0 and not ko.stdout
    assert "tag dell'immagine: lo pubblica image.yml" in ko.stderr
    with pytest.raises(ValueError, match="tag dell'immagine: lo pubblica image.yml"):
        release_target("od-connectors-v0.1.0", ROOT)
