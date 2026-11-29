import csv
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
with (ROOT / "tools" / "sources.tsv").open(newline="") as handle:
    ROWS = list(csv.DictReader(handle, delimiter="\t"))
PROJECTS = [ROOT / "connectors" / r["folder"] for r in ROWS]
for extra in (ROOT / "packages" / "toolkit", ROOT / "server"):
    if (extra / "pyproject.toml").exists():
        PROJECTS.append(extra)


def folder(row):
    return ROOT / "connectors" / row["folder"]


def test_root_licence_is_mit():
    assert "MIT License" in (ROOT / "LICENSE").read_text()


def test_sources_are_the_19_mit_libraries():
    assert len(ROWS) == 19 and {r["licence"] for r in ROWS} == {"MIT"}
    assert not {r["repo"] for r in ROWS} & {
        "opendata-ispra", "opendata-meteo", "egms-client", "ispra-idrogeo", "rainfall-thresholds", "dpc-radar",
    }


@pytest.mark.parametrize("project", PROJECTS, ids=str)
def test_everything_is_mit(project):
    data = tomllib.loads((project / "pyproject.toml").read_text())
    assert data["project"]["license"] == "MIT"
    licence = project / "LICENSE"
    assert not licence.exists() or "MIT License" in licence.read_text()


@pytest.mark.parametrize("row", ROWS, ids=lambda r: r["folder"])
def test_library_has_no_own_lint_ci_or_lock(row):
    data = tomllib.loads((folder(row) / "pyproject.toml").read_text())
    assert "ruff" not in data.get("tool", {})
    assert not (folder(row) / ".github").exists() and not (folder(row) / "uv.lock").exists()
    assert "git" not in str(data.get("tool", {}).get("uv", {}).get("sources", {}))


@pytest.mark.parametrize("row", ROWS, ids=lambda r: r["folder"])
def test_project_urls_point_to_this_repository(row):
    urls = tomllib.loads((folder(row) / "pyproject.toml").read_text())["project"]["urls"]
    assert urls["Source"] == (
        "https://github.com/agent-engineering-studio/open-decision-connectors"
        f"/tree/main/connectors/{row['folder']}"
    )
