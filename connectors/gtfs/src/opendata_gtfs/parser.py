"""Parsing GTFS → fermate. Solo stdlib (zipfile + csv); fetch via httpx.

GTFS è uno zip con `stops.txt` (stop_id, stop_name, stop_lat, stop_lon). Qui
estraiamo le fermate, che il backend normalizza nella tabella `mobility_node`.
La licenza del feed va tracciata dal chiamante (varia per ente).
"""

from __future__ import annotations

import asyncio
import csv
import io
import math
import zipfile
from dataclasses import dataclass
from typing import Any

import httpx

HTTP_TIMEOUT = 60.0

# Difese contro archivi ostili (il feed lo sceglie chi chiama): controllate PRIMA di leggere un byte.
MAX_ENTRIES = 500  # voci dell'archivio
MAX_ENTRY_BYTES = 32 * 1024 * 1024  # dimensione decompressa di ``stops.txt``
MAX_TOTAL_BYTES = 256 * 1024 * 1024  # somma delle dimensioni decompresse dichiarate da tutte le voci
MAX_ROWS = 200_000  # righe di ``stops.txt`` lette (non solo le valide): oltre, il feed si rifiuta
STOPS_FILE = "stops.txt"


class GtfsFeedError(ValueError):
    """Il feed non si può leggere con sicurezza: archivio non valido, troppo grande o con nomi pericolosi."""


@dataclass(frozen=True)
class GtfsStop:
    stop_id: str
    name: str
    lat: float
    lon: float


def _check_names(infos: list[zipfile.ZipInfo]) -> None:
    for info in infos:
        name = info.filename
        parts = name.replace("\\", "/").split("/")
        if (
            not name or "\x00" in name or "\\" in name or name.startswith("/") or ":" in parts[0]
            or ".." in parts
        ):
            raise GtfsFeedError("Il feed contiene un nome di file non ammesso.")


def _find_stops(infos: list[zipfile.ZipInfo]) -> zipfile.ZipInfo | None:
    """``stops.txt`` alla radice o in un'unica cartella (alcuni feed sono impacchettati così)."""
    candidates = [i for i in infos if not i.is_dir() and i.filename.split("/")[-1] == STOPS_FILE
                  and i.filename.count("/") <= 1]
    candidates.sort(key=lambda i: i.filename.count("/"))
    return candidates[0] if candidates else None


def _valid(lat: float, lon: float) -> bool:
    return math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180


def parse_stops(
    zip_bytes: bytes,
    *,
    max_entries: int | None = None,
    max_entry_bytes: int | None = None,
    max_total_bytes: int | None = None,
    max_rows: int | None = None,
) -> list[GtfsStop]:
    """Estrae le fermate da uno zip GTFS in memoria. Righe invalide ignorate.

    L'archivio si controlla prima di leggerlo (``GtfsFeedError`` se non passa): numero di voci, dimensione
    decompressa dichiarata di ogni voce e totale, nomi con ``..``, percorsi assoluti o ``\\``. Non si estrae
    nulla su disco: si legge in streaming solo ``stops.txt``, fermandosi se supera ``max_entry_bytes`` o
    ``max_rows`` righe (``GtfsFeedError``: un feed con più righe non si tronca in silenzio, si rifiuta).
    """
    max_rows = MAX_ROWS if max_rows is None else max_rows
    max_entries = MAX_ENTRIES if max_entries is None else max_entries
    max_entry_bytes = MAX_ENTRY_BYTES if max_entry_bytes is None else max_entry_bytes
    max_total_bytes = MAX_TOTAL_BYTES if max_total_bytes is None else max_total_bytes
    try:
        archive = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile:
        raise GtfsFeedError("Il feed non è un archivio ZIP valido.") from None
    with archive as zf:
        infos = zf.infolist()
        if len(infos) > max_entries:
            raise GtfsFeedError("Il feed contiene troppi file.")
        _check_names(infos)
        if any(i.file_size > max_entry_bytes for i in infos):
            raise GtfsFeedError("Il feed contiene un file troppo grande.")
        if sum(i.file_size for i in infos) > max_total_bytes:
            raise GtfsFeedError("Il feed, decompresso, è troppo grande.")
        info = _find_stops(infos)
        if info is None:
            return []
        if info.flag_bits & 0x1:
            raise GtfsFeedError("Il feed è cifrato.")
        stops: list[GtfsStop] = []
        try:
            with zf.open(info) as fh:
                text = io.TextIOWrapper(_Capped(fh, max_entry_bytes), encoding="utf-8-sig", errors="replace",
                                        newline="")
                for count, row in enumerate(csv.DictReader(text), 1):
                    if count > max_rows:
                        raise GtfsFeedError(f"Il feed contiene troppe fermate (oltre {max_rows}).")
                    try:
                        lat, lon = float(row["stop_lat"]), float(row["stop_lon"])
                        if not _valid(lat, lon):
                            continue
                        stops.append(GtfsStop(
                            stop_id=str(row["stop_id"]).strip(),
                            name=str(row.get("stop_name") or "").strip(),
                            lat=lat,
                            lon=lon,
                        ))
                    except (KeyError, TypeError, ValueError):
                        continue
        except (zipfile.BadZipFile, csv.Error, NotImplementedError, RuntimeError, EOFError, OSError):
            raise GtfsFeedError("Il feed non si può leggere.") from None
    return stops


class _Capped(io.RawIOBase):
    """Legge da ``source`` e solleva ``GtfsFeedError`` se i byte decompressi superano ``limit``."""

    def __init__(self, source: Any, limit: int) -> None:
        self._source, self._left = source, limit

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:
        data = self._source.read(len(buffer))
        self._left -= len(data)
        if self._left < 0:
            raise GtfsFeedError("Il feed contiene un file troppo grande.")
        buffer[: len(data)] = data
        return len(data)


async def fetch_stops(url: str, *, client: Any = None) -> list[GtfsStop]:
    """Scarica un feed GTFS (zip) e ne estrae le fermate.

    ``client`` (facoltativo) ha ``get(url)`` asincrono che dà una risposta httpx già letta: chi espone la funzione
    a indirizzi scelti da altri vi passa un client con tetto sul corpo e controllo degli indirizzi.
    Senza, si usa un ``httpx.AsyncClient`` ordinario.
    """
    if client is not None:
        resp = await client.get(url)
        resp.raise_for_status()
        return await asyncio.to_thread(parse_stops, resp.content)
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT, follow_redirects=True) as own:
        resp = await own.get(url)
        resp.raise_for_status()
        return await asyncio.to_thread(parse_stops, resp.content)
