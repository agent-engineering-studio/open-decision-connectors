"""Lo strumento MCP ``wikidata``: scheda di un comune da Wikidata (popolazione, superficie, sito).

Nella query SPARQL della libreria entra solo il codice ISTAT, già validato dal toolkit come 6 cifre: nessun
testo scritto da chi chiama. L'indirizzo dell'endpoint è fisso (lo sceglie l'operatore con
``WIKIDATA_SPARQL_URL``). La libreria risponde ``None`` sia per «nessun comune» sia per un errore della fonte:
le due cose qui non si distinguono. Rischio di dimensione: il client della libreria non ha tetto sul corpo
(non accetta un client iniettato); la query ha ``LIMIT 1``.
"""

from __future__ import annotations

import re
from contextlib import AsyncExitStack
from typing import Any

from od_connectors_toolkit import CodComune, Operation, ToolRegistry, add_source_tool, source_fields
from pydantic import BaseModel, ConfigDict

from opendata_wikidata import comune_by_istat

__all__ = ["register_tools"]

LABEL = "Wikidata (CC0)"
PAGE = "https://www.wikidata.org/wiki/{qid}"
_QID = re.compile(r"^Q\d{1,12}$")


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Comune(_Params):
    cod_comune: CodComune


async def _comune(params: BaseModel) -> dict[str, Any]:
    p: Comune = params  # type: ignore[assignment]
    out = await comune_by_istat(p.cod_comune)
    if out is None:
        return {"trovato": False, **source_fields(LABEL, None, None)}
    qid = out.get("qid")
    url = PAGE.format(qid=qid) if isinstance(qid, str) and _QID.fullmatch(qid) else None
    return {"trovato": True, **out, **source_fields(LABEL, url, None)}


def register_tools(registry: ToolRegistry, stack: AsyncExitStack) -> None:
    add_source_tool(
        registry,
        name="wikidata",
        intro="Scheda di un comune da Wikidata (dati CC0): popolazione, superficie e sito web.",
        operations=[
            Operation("comune", "Popolazione, superficie e sito di un comune; «trovato» è falso se manca o la fonte tace.", Comune, _comune),
        ],
        libraries=["opendata-wikidata"],
        accepts_urls=False,
        temi=["popolazione"],
    )
