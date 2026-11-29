"""Lo strumento MCP ``statistiche``: i dataflow SDMX di ISTAT, Eurostat e OCSE e i loro dati.

L'indirizzo di ogni agenzia lo sceglie l'operatore (``ISTAT_SDMX_BASE_URL``, ``EUROSTAT_SDMX_BASE_URL``,
``OECD_SDMX_BASE_URL``): chi chiama sceglie solo l'agenzia, mai un indirizzo.
"""

from __future__ import annotations

import os
import re
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from io import BytesIO
from typing import Annotated, Any, Literal
from urllib.parse import quote
from xml.etree import ElementTree

import httpx
from cachetools import TTLCache
from mcp.server.mcpserver.exceptions import ToolError
from od_connectors_toolkit import (
    CappedClient,
    Limit,
    Operation,
    ParamReason,
    Testo,
    ToolRegistry,
    add_source_tool,
    source_fields,
)
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

from opendata_sdmx import SdmxClient, SdmxError
from opendata_sdmx import client as sdmx_client
from opendata_sdmx.client import _normalize_base

__all__ = ["register_tools"]

MAX_CSV_CHARS = 120_000
MAX_VALUES = 50  # codici mostrati per dimensione
# L'elenco dei dataflow di Eurostat (anche solo gli «stub») pesa circa 7 MB e quello dell'OCSE circa 10 MB: il tetto
# del toolkit (5 MiB) non basta per quelle due letture.
CATALOGO_MAX_BYTES = 16 * 1024 * 1024
CATALOGO_TTL = 3600
_CATALOGHI: TTLCache = TTLCache(maxsize=4, ttl=CATALOGO_TTL)  # base -> dataflow già letti (piccoli)
E_NOT_FOUND = "Dataflow non trovato: controlla l'identificativo con l'operazione «cerca»."


@dataclass(frozen=True)
class Agenzia:
    nome: str  # etichetta della fonte
    elenco: str  # ``dataflow/<elenco>``: l'agenzia SDMX da elencare
    env: str  # variabile con cui l'operatore sceglie l'indirizzo
    predefinito: str
    verifica_da_env: bool  # solo l'ISTAT segue ``ISTAT_VERIFY_SSL``; le altre verificano sempre il TLS
    etichette: bool = True  # CSV con le etichette dei codici (labels=both); Eurostat le rifiuta (risponde in XML)
    xml: bool = False  # le strutture si chiedono in SDMX-ML (Eurostat risponde 406 a SDMX-JSON)


AGENZIE: dict[str, Agenzia] = {
    "istat": Agenzia("ISTAT", "IT1", "ISTAT_SDMX_BASE_URL", "https://esploradati.istat.it/SDMXWS/rest", True),
    "eurostat": Agenzia("Eurostat", "ESTAT", "EUROSTAT_SDMX_BASE_URL",
                        "https://ec.europa.eu/eurostat/api/dissemination/sdmx/2.1", False, False, True),
    "ocse": Agenzia("OCSE", "all", "OECD_SDMX_BASE_URL", "https://sdmx.oecd.org/public/rest", False),
}

_DATAFLOW_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.@-]{0,59}$")
_DATAFLOW_OCSE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.@-]{0,59},[A-Za-z0-9][A-Za-z0-9_.@-]{0,59}$")
_CHIAVE = re.compile(r"^(?!\.+$)[A-Za-z0-9_.+@-]{0,200}$")  # niente chiavi di soli punti
_PERIODO = re.compile(r"^\d{4}(-\d{2}(-\d{2})?)?$")


def _matching(pattern: re.Pattern[str], reason: str):
    def check(value: Any) -> str:
        if not isinstance(value, str) or not pattern.fullmatch(value.strip()):
            raise ParamReason(reason)
        return value.strip()

    return check


def _ultimi(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 20:
        raise ParamReason("ultimi va da 1 a 20")
    return value


E_DATAFLOW = "serve l'identificativo di un dataflow (lettere, cifre, _ . - @)"


def _dataflow(value: Any) -> str:
    """Un identificativo, oppure ``<agencyID>,<id>`` (la virgola vale solo per l'OCSE: lo ricontrolla ``_Flow``)."""
    if not isinstance(value, str) or not (
            _DATAFLOW_ID.fullmatch(value.strip()) or _DATAFLOW_OCSE.fullmatch(value.strip())):
        raise ParamReason(E_DATAFLOW)
    return value.strip()


def _agenzia(value: Any) -> str:
    if not isinstance(value, str) or value.strip() not in AGENZIE:
        raise ParamReason("l'agenzia è istat, eurostat o ocse")
    return value.strip()


DataflowId = Annotated[str, Field(min_length=1, max_length=121), BeforeValidator(_dataflow)]
Nome = Annotated[Literal["istat", "eurostat", "ocse"], BeforeValidator(_agenzia)]
Chiave = Annotated[
    str, Field(max_length=200),
    BeforeValidator(_matching(_CHIAVE, "serve una chiave SDMX (codici separati da punti)")),
]
Periodo = Annotated[
    str, Field(pattern=r"^\d{4}(-\d{2}(-\d{2})?)?$"),
    BeforeValidator(_matching(_PERIODO, "serve un periodo AAAA, AAAA-MM o AAAA-MM-GG")),
]
Ultimi = Annotated[int, Field(ge=1, le=20), BeforeValidator(_ultimi)]


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


_AGENZIA = Field("istat", description="Agenzia: istat (predefinita), eurostat o ocse.")


class _Flow(_Params):
    @model_validator(mode="after")
    def _comma_only_for_ocse(self):
        if "," in getattr(self, "dataflow_id", "") and self.agenzia != "ocse":  # type: ignore[attr-defined]
            raise ParamReason(E_DATAFLOW)
        return self


class Cerca(_Params):
    testo: Testo
    limit: Limit(50, 20)
    agenzia: Nome = _AGENZIA


class Dettaglio(_Flow):
    dataflow_id: DataflowId = Field(description="Identificativo; per l'OCSE «agencyID,id» come lo dà «cerca».")
    agenzia: Nome = _AGENZIA


class Dati(_Flow):
    dataflow_id: DataflowId = Field(description="Identificativo; per l'OCSE «agencyID,id» come lo dà «cerca».")
    agenzia: Nome = _AGENZIA
    chiave: Chiave | None = Field(None, description="Chiave SDMX: un codice per dimensione, separati da punti.")
    da: Periodo | None = Field(None, description="Primo periodo: AAAA, AAAA-MM o AAAA-MM-GG.")
    a: Periodo | None = Field(None, description="Ultimo periodo: AAAA, AAAA-MM o AAAA-MM-GG.")
    ultimi: Ultimi | None = Field(None, description="Solo le ultime N osservazioni per serie (1-20).")


@asynccontextmanager
async def _sdmx(agenzia: str, limit_bytes: int | None = None) -> AsyncIterator[SdmxClient]:
    """Il client SDMX dell'agenzia, con il corpo di ogni risposta, redirect compresi, fermo al tetto del toolkit.

    L'indirizzo lo sceglie l'operatore, quindi non serve ``safe_client``. Il TLS è sempre verificato, tranne per
    l'ISTAT, dove vale ``ISTAT_VERIFY_SSL`` (letto dalla libreria).
    """
    ag = AGENZIE[agenzia]
    http = SdmxClient.new_http_client(verify=sdmx_client.VERIFY_SSL if ag.verifica_da_env else True)
    try:
        async with SdmxClient(base_url=_base(agenzia), client=CappedClient(http, limit_bytes)) as client:
            yield client
    finally:
        await http.aclose()


def _base(agenzia: str) -> str:
    ag = AGENZIE[agenzia]
    return _normalize_base(os.getenv(ag.env) or ag.predefinito)


def _split(agenzia: str, dataflow_id: str) -> tuple[str, str]:
    """(agencyID, id): per l'OCSE il dataflow è «agencyID,id», per le altre l'agenzia è quella dell'elenco."""
    if agenzia == "ocse":
        agency, _, flow = dataflow_id.partition(",")
        if flow:
            return agency, flow
        return AGENZIE[agenzia].elenco, dataflow_id
    return AGENZIE[agenzia].elenco, dataflow_id


def _seg(value: str) -> str:
    return quote(value, safe="@")  # già validato: lettere, cifre, _ . - @


def _dataflows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    body = payload.get("data", payload) if isinstance(payload, dict) else {}
    out: list[dict[str, Any]] = []
    for flow in body.get("dataflows") or []:
        names = flow.get("names") or {}
        out.append({
            "id": flow.get("id"), "agenzia": flow.get("agencyID"), "versione": flow.get("version"),
            "nome": names.get("it") or names.get("en") or flow.get("name"), "nome_en": names.get("en"),
        })
    return out


def _dataflows_xml(text: str) -> list[dict[str, Any]]:
    """I dataflow di un messaggio SDMX-ML 2.1, nella stessa forma di ``_dataflows``.

    Mai DOCTYPE né entità (niente XXE né espansioni): il messaggio si rifiuta. Si legge a flusso e si scarta ogni
    elemento già letto, perché l'elenco di Eurostat pesa diversi MB.
    """
    head = text[:4096].lower()
    if "<!doctype" in head or "<!entity" in head or "<!doctype" in text.lower() or "<!entity" in text.lower():
        raise SdmxError("SDMX-ML con DOCTYPE o entità rifiutato")
    out: list[dict[str, Any]] = []
    try:
        for _, elem in ElementTree.iterparse(BytesIO(text.encode("utf-8")), events=("end",)):
            if elem.tag.rpartition("}")[2] != "Dataflow":
                continue
            names = {n.get("{http://www.w3.org/XML/1998/namespace}lang"): (n.text or "").strip()
                     for n in elem if n.tag.rpartition("}")[2] == "Name"}
            out.append({"id": elem.get("id"), "agenzia": elem.get("agencyID"), "versione": elem.get("version"),
                        "nome": names.get("it") or names.get("en"), "nome_en": names.get("en")})
            elem.clear()
    except ElementTree.ParseError:
        raise SdmxError("SDMX-ML non valido") from None
    return out


def _dimensions(payload: Any) -> list[dict[str, Any]] | None:
    """Le dimensioni e i codici ammessi, da un ``availableconstraint`` SDMX-JSON."""
    found: list[dict[str, Any]] = []

    def code(value: Any) -> str:
        return str(value.get("id", value)) if isinstance(value, dict) else str(value)

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "keyValues" and isinstance(value, list):
                    for item in value:
                        if isinstance(item, dict) and item.get("id"):
                            values = [code(v) for v in item.get("values") or []]
                            found.append({"id": item["id"], "totale_valori": len(values),
                                          "valori": values[:MAX_VALUES], "troncato": len(values) > MAX_VALUES})
                else:
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(payload)
    return found or None


async def _cerca(params: BaseModel) -> dict[str, Any]:
    p: Cerca = params  # type: ignore[assignment]
    ag = AGENZIE[p.agenzia]
    base = _base(p.agenzia)
    try:
        if ag.xml:
            every = _CATALOGHI.get(base)
            if every is None:
                async with _sdmx(p.agenzia, CATALOGO_MAX_BYTES) as c:
                    every = _dataflows_xml(await c.get_xml(f"dataflow/{ag.elenco}", params={"detail": "allstubs"}))
                _CATALOGHI[base] = every
        else:
            async with _sdmx(p.agenzia, None if p.agenzia == "istat" else CATALOGO_MAX_BYTES) as c:
                every = _dataflows(await c.get_json(f"dataflow/{ag.elenco}"))
    except SdmxError:
        raise ToolError(f"{ag.nome} non ha risposto in modo utilizzabile.") from None
    if p.agenzia == "ocse":  # l'identificativo da riusare in dettaglio e dati è «agencyID,id»
        every = [{**f, "id": f"{f['agenzia']},{f['id']}"} if f.get("agenzia") else f for f in every]
    needle = p.testo.lower()
    matched = [f for f in every
               if needle in " ".join(str(f.get(k) or "") for k in ("id", "nome", "nome_en")).lower()]
    results = []
    for f in matched[: p.limit]:
        agency, flow = _split(p.agenzia, str(f["id"]))
        results.append({**f, "url": f"{base}/dataflow/{_seg(agency)}/{_seg(flow)}"})
    return {"totale_catalogo": len(every), "trovati": len(matched), "risultati": results,
            **source_fields(ag.nome, f"{base}/dataflow/{ag.elenco}", None)}


async def _dettaglio(params: BaseModel) -> dict[str, Any]:
    p: Dettaglio = params  # type: ignore[assignment]
    ag = AGENZIE[p.agenzia]
    agency, flow = _split(p.agenzia, p.dataflow_id)
    try:
        async with _sdmx(p.agenzia) as c:
            path = f"dataflow/{_seg(agency)}/{_seg(flow)}/latest"
            dimensions = None
            if ag.xml:  # Eurostat non offre availableconstraint (405): niente dimensioni
                flows = _dataflows_xml(await c.get_xml(path))
            else:
                flows = _dataflows(await c.get_json(path))
                try:  # le dimensioni sono un di più: senza, la scheda resta valida
                    constraints = await c.get_json(f"availableconstraint/{_seg(flow)}/all/all",
                                                   params={"mode": "available"})
                    dimensions = _dimensions(constraints)
                except SdmxError:
                    pass
    except SdmxError:
        raise ToolError(f"{ag.nome} non ha risposto in modo utilizzabile.") from None
    if not flows:
        raise ToolError(E_NOT_FOUND)
    return {"dataflow": flows[0], "dimensioni": dimensions,
            **source_fields(ag.nome, f"{_base(p.agenzia)}/dataflow/{_seg(agency)}/{_seg(flow)}", None)}


async def _dati(params: BaseModel) -> dict[str, Any]:
    p: Dati = params  # type: ignore[assignment]
    ag = AGENZIE[p.agenzia]
    query: dict[str, Any] = {}
    if p.da:
        query["startPeriod"] = p.da
    if p.a:
        query["endPeriod"] = p.a
    if p.ultimi is not None:
        query["lastNObservations"] = p.ultimi
    key = quote(p.chiave.strip(), safe=".+@") if p.chiave and p.chiave.strip() else "all"
    if p.agenzia == "ocse":
        agency, flow = _split(p.agenzia, p.dataflow_id)
        path = f"data/{_seg(agency)},{_seg(flow)},/{key}"  # versione vuota = l'ultima («latest» dà 400)
    else:
        path = f"data/{_seg(p.dataflow_id)}/{key}"
    try:
        async with _sdmx(p.agenzia) as c:
            csv = await c.get_csv(path, params=query, labels=ag.etichette)
    except SdmxError:
        raise ToolError(f"{ag.nome} non ha risposto in modo utilizzabile.") from None
    if csv.lstrip().startswith("<"):  # un messaggio XML al posto del CSV: la fonte non ha capito la richiesta
        raise ToolError(f"{ag.nome} non ha risposto in modo utilizzabile.")
    size = len(csv)
    truncated = size > MAX_CSV_CHARS
    if truncated:
        csv = (csv[:MAX_CSV_CHARS] + f"\n…[CSV troncato a {MAX_CSV_CHARS} caratteri su {size}; "
               "restringi con chiave, da, a o ultimi]")
    url = str(httpx.URL(f"{_base(p.agenzia)}/{path}").copy_merge_params(query))
    return {"dataflow_id": p.dataflow_id, "csv": csv, "troncato": truncated, "dimensione_caratteri": size,
            "richiesta": query, **source_fields(ag.nome, url, None)}


def register_tools(registry: ToolRegistry, stack: AsyncExitStack) -> None:
    add_source_tool(
        registry,
        name="statistiche",
        intro="Statistiche ufficiali (SDMX) di ISTAT, Eurostat e OCSE: cerca i dataflow, ne legge le dimensioni e ne "
              "scarica i dati. `agenzia`: istat (predefinita), eurostat, ocse.",
        operations=[
            Operation("cerca", "Cerca dataflow per parola nel codice o nel nome.", Cerca, _cerca),
            Operation("dettaglio", "Scheda di un dataflow: nome, dimensioni e codici ammessi.", Dettaglio,
                      _dettaglio),
            Operation("dati", "Osservazioni di un dataflow in CSV, filtrabili per chiave e periodo.", Dati, _dati),
        ],
        libraries=["opendata-sdmx"],
        accepts_urls=False,
        temi=["popolazione"],
    )
