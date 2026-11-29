"""Da un tag `<distribuzione>-v<versione>` ricava distribuzione e cartella del pacchetto da rilasciare."""

from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path

TAG = re.compile(r"^(?P<nome>.+)-v(?P<versione>\d[^/\s]*)$")


def _pacchetti(root: Path) -> dict[str, tuple[str, Path]]:
    trovati: dict[str, tuple[str, Path]] = {}
    for pattern in ("packages/*/pyproject.toml", "connectors/*/pyproject.toml"):
        for toml in sorted(root.glob(pattern)):
            progetto = tomllib.loads(toml.read_text())["project"]
            trovati[progetto["name"]] = (progetto["version"], toml.parent.relative_to(root))
    return trovati


def release_target(tag: str, root: Path) -> tuple[str, Path]:
    if tag.startswith("od-connectors-v"):
        raise ValueError(f"Il tag {tag} è il tag dell'immagine: lo pubblica image.yml, non release.yml")
    m = TAG.match(tag)
    if not m:
        raise ValueError(f"Tag non riconosciuto: {tag}")
    nome, versione = m["nome"], m["versione"]
    pacchetti = _pacchetti(root)
    if nome not in pacchetti:
        raise ValueError(f"Nessun pacchetto si chiama {nome}")
    attuale, cartella = pacchetti[nome]
    if attuale != versione:
        raise ValueError(f"Il tag {tag} non corrisponde alla versione {attuale} di {nome}")
    return nome, cartella


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("uso: release_target.py <distribuzione>-v<versione>", file=sys.stderr)
        return 1
    try:
        nome, cartella = release_target(argv[1], Path(__file__).resolve().parents[1])
    except ValueError as errore:
        print(errore, file=sys.stderr)
        return 1
    print(nome, cartella.as_posix())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
