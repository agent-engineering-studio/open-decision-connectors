"""Lo strumento MCP ``landscape``: piano paesaggistico regionale, a che stato è e quali tutele toccano un punto.

Gli indirizzi dei servizi regionali sono fissi (li sceglie l'operatore con ``PPTR_PUGLIA_IDENTIFY_URL`` e
``PPR_SARDEGNA_WFS_URL``): chi chiama passa solo un nome di regione, coordinate e il codice del comune. Gli
adattatori scaricano con un client proprio, senza il tetto sul corpo (non accettano un client iniettato); il
rischio è limitato perché l'indirizzo non lo sceglie chi chiama.
"""

from __future__ import annotations

from contextlib import AsyncExitStack
from typing import Any

from od_connectors_toolkit import (
    CodComune,
    Lat,
    Lon,
    Operation,
    Testo,
    ToolRegistry,
    add_source_tool,
    source_fields,
)
from pydantic import BaseModel, ConfigDict

import opendata_landscape

__all__ = ["register_tools"]

LABEL_NO_REGION = "Piani paesaggistici regionali"
NOTE_NOT_COVERED = "Regione non coperta o servizio non interrogabile: il vincolo è da verificare."
_REGION_MAX = 80


def _label(regione: Any) -> str:
    text = " ".join(str(regione or "").split())[:_REGION_MAX]
    return f"Regione {text} – piano paesaggistico" if text else LABEL_NO_REGION


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Stato(_Params):
    regione: Testo


class Vincolo(_Params):
    lat: Lat
    lon: Lon
    cod_comune: CodComune


async def _stato(params: BaseModel) -> dict[str, Any]:
    p: Stato = params  # type: ignore[assignment]
    status = opendata_landscape.landscape_service_status(regione=p.regione)
    return {**status, **source_fields(_label(status.get("regione")), status.get("service_url"), None)}


async def _vincolo(params: BaseModel) -> dict[str, Any]:
    p: Vincolo = params  # type: ignore[assignment]
    found = await opendata_landscape.constraint_at(lat=p.lat, lon=p.lon, cod_comune=p.cod_comune)
    if found is None:
        return {"coperto": False, "nota": NOTE_NOT_COVERED, **source_fields(LABEL_NO_REGION, None, None)}
    status = opendata_landscape.landscape_service_status(regione=found.regione)
    return {
        "coperto": True, "vincolato": found.vincolato, "tutele": list(found.tutele),
        "regione": found.regione, "licenza": found.licenza,
        **source_fields(_label(found.regione), status.get("service_url") or found.source_url, None),
    }


def register_tools(registry: ToolRegistry, stack: AsyncExitStack) -> None:
    add_source_tool(
        registry,
        name="landscape",
        intro="Il piano paesaggistico regionale (Puglia e Sardegna): stato del servizio e tutele in un punto.",
        operations=[
            Operation("stato", "Dice se il piano paesaggistico della regione è un servizio interrogabile.",
                      Stato, _stato),
            Operation("vincolo", "Tutele paesaggistiche vincolanti in un punto (coordinate e codice del comune).",
                      Vincolo, _vincolo),
        ],
        libraries=["opendata-landscape"],
        accepts_urls=False,
        temi=["territorio"],
    )
