import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NESSUNA = "nessuna sostituzione: i rischi naturali andranno con la situation room Limen"


def _old_tools() -> list[tuple[str, str]]:
    righe = [r for r in (ROOT / "tools/old_tool_names.txt").read_text().splitlines() if r and not r.startswith("#")]
    return [tuple(r.split("\t")) for r in righe]


def _sezione(testo: str, inizio: str) -> str:
    pezzo = testo.split(inizio, 1)[1]
    return re.split(r"\n#{1,2} ", pezzo, maxsplit=1)[0]


def _mapped_text() -> str:
    readme = _sezione((ROOT / "README.md").read_text(), "## Che cosa cambia per opendata-ai")
    non_operazioni = _sezione((ROOT / "MCP_TOOLS.md").read_text(), "## Non diventano operazioni")
    return readme + "\n" + non_operazioni


def test_fixture_has_the_known_counts():
    per_server: dict[str, int] = {}
    for server, _ in _old_tools():
        per_server[server] = per_server.get(server, 0) + 1
    assert per_server == {
        "bdap-mcp-server": 1, "centriditalia-mcp-server": 5, "ckan-mcp-server": 12, "ispra-mcp-server": 1,
        "istat-mcp-server": 10, "ods-mcp-server": 3, "opencoesione-mcp-server": 8, "openpnrr-mcp-server": 6,
        "osm-mcp": 19, "socrata-mcp-server": 3, "web-mcp": 2}
    assert "commit d2f8541" in (ROOT / "tools/old_tool_names.txt").read_text().splitlines()[1]


def test_every_old_tool_is_mapped():
    testo = _mapped_text()
    mancanti = [n for _, n in _old_tools() if not re.search(rf"`{re.escape(n)}\b", testo)]
    assert not mancanti, f"strumenti senza sostituto né motivo: {mancanti}"


def test_ispra_has_no_replacement():
    righe = [r for r in _mapped_text().splitlines() if "`ispra_risk_indicators" in r and r.startswith("|")]
    assert len(righe) == 1 and righe[0].split("|")[2].strip() == NESSUNA
