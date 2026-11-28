"""Lo strumento MCP ``istat``: i dataflow dell'ISTAT (SDMX) e i loro dati.

L'indirizzo dell'ISTAT è fisso (lo sceglie l'operatore con ``ISTAT_SDMX_BASE_URL``): chi chiama non passa indirizzi.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Annotated, Any
from urllib.parse import quote

import httpx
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
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from opendata_sdmx import SdmxClient, SdmxError, data_path, df_ref
from opendata_sdmx.client import _normalize_base

__all__ = ["register_tools"]

AGENCY = "IT1"
LABEL = "ISTAT"
MAX_CSV_CHARS = 120_000
MAX_VALUES = 50  # codici mostrati per dimensione
E_SOURCE = "L'ISTAT non ha risposto in modo utilizzabile."
E_NOT_FOUND = "Dataflow non trovato: controlla l'identificativo con l'operazione «cerca»."

_DATAFLOW_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.@-]{0,59}$")
_CHIAVE = re.compile(r"^[A-Za-z0-9_.+@-]{0,200}$")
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


DataflowId = Annotated[
    str, Field(min_length=1, max_length=60),
    BeforeValidator(_matching(_DATAFLOW_ID, "serve l'identificativo di un dataflow (lettere, cifre, _ . - @)")),
]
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


class Cerca(_Params):
    testo: Testo
    limit: Limit(50, 20)


class Dettaglio(_Params):
    dataflow_id: DataflowId


class Dati(_Params):
    dataflow_id: DataflowId
    chiave: Chiave | None = Field(None, description="Chiave SDMX: un codice per dimensione, separati da punti.")
    da: Periodo | None = Field(None, description="Primo periodo: AAAA, AAAA-MM o AAAA-MM-GG.")
    a: Periodo | None = Field(None, description="Ultimo periodo: AAAA, AAAA-MM o AAAA-MM-GG.")
    ultimi: Ultimi | None = Field(None, description="Solo le ultime N osservazioni per serie (1-20).")


@asynccontextmanager
async def _sdmx() -> AsyncIterator[SdmxClient]:
    """Il client SDMX con il corpo di ogni risposta, redirect compresi, fermo al tetto del toolkit.

    Il client HTTP è quello della libreria (con la sua verifica TLS, che lo strumento non cambia): l'indirizzo
    dell'ISTAT lo sceglie l'operatore, quindi non serve ``safe_client``.
    """
    http = SdmxClient.new_http_client()
    try:
        async with SdmxClient(client=CappedClient(http)) as client:
            yield client
    finally:
        await http.aclose()


def _base() -> str:
    return _normalize_base(None)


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
    try:
        async with _sdmx() as c:
            payload = await c.get_json(f"dataflow/{AGENCY}")
    except SdmxError:
        raise ToolError(E_SOURCE) from None
    every = _dataflows(payload)
    needle = p.testo.lower()
    matched = [f for f in every
               if needle in " ".join(str(f.get(k) or "") for k in ("id", "nome", "nome_en")).lower()]
    results = [{**f, "url": f"{_base()}/dataflow/{AGENCY}/{quote(str(f['id']), safe='')}"}
               for f in matched[: p.limit]]
    return {"totale_catalogo": len(every), "trovati": len(matched), "risultati": results,
            **source_fields(LABEL, f"{_base()}/dataflow/{AGENCY}", None)}


async def _dettaglio(params: BaseModel) -> dict[str, Any]:
    p: Dettaglio = params  # type: ignore[assignment]
    try:
        async with _sdmx() as c:
            payload = await c.get_json(f"dataflow/{df_ref(AGENCY, p.dataflow_id, 'latest')}")
            flows = _dataflows(payload)
            try:  # le dimensioni sono un di più: senza, la scheda resta valida
                constraints = await c.get_json(f"availableconstraint/{p.dataflow_id}/all/all",
                                               params={"mode": "available"})
                dimensions = _dimensions(constraints)
            except SdmxError:
                dimensions = None
    except SdmxError:
        raise ToolError(E_SOURCE) from None
    if not flows:
        raise ToolError(E_NOT_FOUND)
    return {"dataflow": flows[0], "dimensioni": dimensions,
            **source_fields(LABEL, f"{_base()}/dataflow/{AGENCY}/{quote(p.dataflow_id, safe='')}", None)}


async def _dati(params: BaseModel) -> dict[str, Any]:
    p: Dati = params  # type: ignore[assignment]
    query: dict[str, Any] = {}
    if p.da:
        query["startPeriod"] = p.da
    if p.a:
        query["endPeriod"] = p.a
    if p.ultimi is not None:
        query["lastNObservations"] = p.ultimi
    path = data_path(p.dataflow_id, p.chiave)
    try:
        async with _sdmx() as c:
            csv = await c.get_csv(path, params=query)
    except SdmxError:
        raise ToolError(E_SOURCE) from None
    size = len(csv)
    truncated = size > MAX_CSV_CHARS
    if truncated:
        csv = (csv[:MAX_CSV_CHARS] + f"\n…[CSV troncato a {MAX_CSV_CHARS} caratteri su {size}; "
               "restringi con chiave, da, a o ultimi]")
    url = str(httpx.URL(f"{_base()}/{path}").copy_merge_params(query))
    return {"dataflow_id": p.dataflow_id, "csv": csv, "troncato": truncated, "dimensione_caratteri": size,
            "richiesta": query, **source_fields(LABEL, url, None)}


def register_tools(registry: ToolRegistry, stack: AsyncExitStack) -> None:
    add_source_tool(
        registry,
        name="istat",
        intro="Statistiche ufficiali dell'ISTAT (SDMX): cerca i dataflow, ne legge le dimensioni e ne scarica i dati.",
        operations=[
            Operation("cerca", "Cerca dataflow ISTAT per parola nel codice o nel nome.", Cerca, _cerca),
            Operation("dettaglio", "Scheda di un dataflow: nome, dimensioni e codici ammessi.", Dettaglio,
                      _dettaglio),
            Operation("dati", "Osservazioni di un dataflow in CSV, filtrabili per chiave e periodo.", Dati, _dati),
        ],
        libraries=["opendata-sdmx"],
        accepts_urls=False,
        temi=["popolazione"],
    )
