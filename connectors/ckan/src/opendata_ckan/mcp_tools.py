"""Lo strumento MCP ``cataloghi``: cerca dataset e ne legge le righe sui portali CKAN, OpenDataSoft e Socrata.

Il portale lo sceglie chi chiama (parametro ``portale``): ogni richiesta passa da ``safe_client`` del toolkit,
anche i redirect, e ogni risposta è fermata al tetto del toolkit (``MAX_BODY_BYTES``).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal
from urllib.parse import quote, urlsplit

from mcp.server.mcpserver.exceptions import ToolError
from od_connectors_toolkit import (
    CappedClient,
    Limit,
    Operation,
    ParamReason,
    PublicUrl,
    Testo,
    ToolRegistry,
    UnsafeAddress,
    add_source_tool,
    safe_client,
    source_fields,
)
from opendata_opendatasoft import DEFAULT_BASE_URL as ODS_DEFAULT_BASE_URL
from opendata_opendatasoft import OpenDataSoftClient, OpenDataSoftError
from opendata_socrata import DEFAULT_BASE_URL as SOCRATA_DEFAULT_BASE_URL
from opendata_socrata import SocrataClient, SocrataError
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator

from opendata_ckan import DEFAULT_BASE_URL as CKAN_DEFAULT_BASE_URL
from opendata_ckan import CkanClient, CkanError

__all__ = ["register_tools"]

SEARCH_MAX = 20
E_SOURCE = "Il portale non ha risposto in modo utilizzabile."
E_INTERNAL = "L'indirizzo non può puntare a una rete interna."
TIMEOUT = 20.0

Piattaforma = Literal["ckan", "opendatasoft", "socrata"]
DEFAULTS = {
    "ckan": CKAN_DEFAULT_BASE_URL,
    "opendatasoft": ODS_DEFAULT_BASE_URL,
    "socrata": SOCRATA_DEFAULT_BASE_URL,
}
NAMES = {"ckan": "CKAN", "opendatasoft": "OpenDataSoft", "socrata": "Socrata"}


def _identificativo(value: Any) -> str:
    reason = "serve l'identificativo del dataset (lettere, cifre, - _ . :)"
    if not isinstance(value, str):
        raise ParamReason(reason)
    text = value.strip()
    if not (1 <= len(text) <= 200) or not text[0].isalnum() or not text.isascii():
        raise ParamReason(reason)
    if any(not (c.isalnum() or c in "-_.:") for c in text):
        raise ParamReason(reason)
    return text


Identificativo = Annotated[str, Field(min_length=1, max_length=200), BeforeValidator(_identificativo)]


class _Params(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Cerca(_Params):
    piattaforma: Piattaforma
    testo: Testo
    portale: PublicUrl | None = Field(None, description="Indirizzo del portale; se manca, quello predefinito.")
    limit: Limit(100, 5) = Field(description="Risultati da restituire (al massimo 20 per «cerca»).")

    @field_validator("limit")
    @classmethod
    def _at_most_20(cls, value: int) -> int:
        if value > SEARCH_MAX:
            raise ParamReason(f"il limite va da 1 a {SEARCH_MAX}")
        return value


class Dettaglio(_Params):
    piattaforma: Piattaforma
    id: Identificativo
    portale: PublicUrl | None = None


class Righe(_Params):
    piattaforma: Piattaforma
    id: Identificativo
    testo: Testo | None = Field(None, description="Testo da cercare nelle righe.")
    limit: Limit(100, 20)
    portale: PublicUrl | None = None


# --- rete ---------------------------------------------------------------------------------------------------


@asynccontextmanager
async def _http() -> AsyncIterator[CappedClient]:
    client = safe_client(timeout=TIMEOUT, headers={"Accept": "application/json"})
    try:
        yield CappedClient(client)  # corpo fermo a MAX_BODY_BYTES: la fonte è scelta da chi chiama
    finally:
        await client.aclose()


def _failure(exc: Exception) -> ToolError:
    """Il messaggio per chi chiama: fisso, mai il testo che ha scritto la fonte."""
    if isinstance(exc.__cause__, UnsafeAddress):
        return ToolError(E_INTERNAL)
    return ToolError(E_SOURCE)


_SOURCE_ERRORS = (CkanError, OpenDataSoftError, SocrataError)

# --- riduzione delle risposte (dalla logica dei server ckan-mcp, ods-mcp, socrata-mcp) -----------------------

_KEEP_RESOURCE_FIELDS = {"id", "url", "name", "format", "description", "mimetype", "size"}
_KEEP_PACKAGE_FIELDS = {
    "id", "name", "title", "notes", "license_title", "metadata_modified", "organization", "resources", "tags",
}
_KEEP_META = {"title", "description", "theme", "keyword", "publisher", "license", "modified", "records_count"}
_DESC_MAX = 400


def _truncate(text: Any) -> Any:
    return text[:_DESC_MAX] + "…" if isinstance(text, str) and len(text) > _DESC_MAX else text


def _slim_package(pkg: dict[str, Any]) -> dict[str, Any]:
    slim: dict[str, Any] = {k: pkg[k] for k in _KEEP_PACKAGE_FIELDS if k in pkg}
    if "notes" in slim:
        slim["notes"] = _truncate(slim["notes"])
    if isinstance(slim.get("organization"), dict):
        slim["organization"] = slim["organization"].get("name", "")
    if isinstance(slim.get("resources"), list):
        slim["resources"] = [{k: r[k] for k in _KEEP_RESOURCE_FIELDS if k in r}
                             for r in slim["resources"] if isinstance(r, dict)]
    if isinstance(slim.get("tags"), list):
        slim["tags"] = [t.get("name", "") for t in slim["tags"] if isinstance(t, dict)]
    return slim


def _slim_ods(item: dict[str, Any]) -> dict[str, Any]:
    default = (item.get("metas") or {}).get("default") or {}
    slim: dict[str, Any] = {"dataset_id": item.get("dataset_id")}
    for k in _KEEP_META:
        if default.get(k) not in (None, "", []):
            slim[k] = default[k]
    if "description" in slim:
        slim["description"] = _truncate(slim["description"])
    return slim


def _slim_socrata_result(item: dict[str, Any]) -> dict[str, Any]:
    resource = item.get("resource") or {}
    classification = item.get("classification") or {}
    slim: dict[str, Any] = {"dataset_id": resource.get("id")}
    for key, value in (("title", resource.get("name")), ("description", _truncate(resource.get("description"))),
                       ("type", resource.get("type")), ("updated_at", resource.get("updatedAt")),
                       ("category", classification.get("domain_category")),
                       ("tags", classification.get("domain_tags")), ("permalink", item.get("permalink"))):
        if value:
            slim[key] = value
    return slim


def _slim_socrata_view(item: dict[str, Any]) -> dict[str, Any]:
    slim: dict[str, Any] = {"dataset_id": item.get("id")}
    for k in ("name", "category", "tags"):
        if item.get(k):
            slim[k] = item[k]
    if item.get("description"):
        slim["description"] = _truncate(item["description"])
    if isinstance(item.get("columns"), list):
        slim["columns"] = [{"name": c.get("name"), "field_name": c.get("fieldName"), "type": c.get("dataTypeName")}
                           for c in item["columns"] if isinstance(c, dict)]
    return slim


def _ods_search(text: str) -> str:
    """Il filtro ODSQL di ricerca testuale: backslash e virgolette del testo sono protetti."""
    return 'search("' + text.replace("\\", "\\\\").replace('"', '\\"') + '")'


def _day(value: Any) -> str | date | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value, UTC).date()
        except (OverflowError, OSError, ValueError):
            return None
    return value if isinstance(value, str) else None


# --- operazioni -----------------------------------------------------------------------------------------------


def _portal(piattaforma: str, portale: str | None) -> tuple[str, str]:
    base = (portale or DEFAULTS[piattaforma]).rstrip("/")
    return base, urlsplit(base).hostname or ""


def _label(piattaforma: str, host: str) -> str:
    return f"{NAMES[piattaforma]} ({host})"


def _page(piattaforma: str, base: str, dataset: str) -> str:
    safe = quote(dataset, safe="")
    return {
        "ckan": f"{base}/dataset/{safe}",
        "opendatasoft": f"{base}/explore/dataset/{safe}/",
        "socrata": f"{base}/d/{safe}",
    }[piattaforma]


async def _cerca(params: BaseModel) -> dict[str, Any]:
    p: Cerca = params  # type: ignore[assignment]
    base, host = _portal(p.piattaforma, p.portale)
    try:
        async with _http() as http:
            if p.piattaforma == "ckan":
                async with CkanClient(client=http) as c:  # type: ignore[arg-type]
                    found = await c.action("package_search", base_url=base,
                                           params={"q": p.testo, "rows": p.limit})
                total = found.get("count", 0)
                items = [_slim_package(x) for x in found.get("results", []) if isinstance(x, dict)]
            elif p.piattaforma == "opendatasoft":
                async with OpenDataSoftClient(client=http) as c:  # type: ignore[arg-type]
                    found = await c.search_datasets(base_url=base, where=_ods_search(p.testo), limit=p.limit)
                total = found.get("total_count", 0)
                items = [_slim_ods(x) for x in found.get("results", []) if isinstance(x, dict)]
            else:
                async with SocrataClient(client=http) as c:  # type: ignore[arg-type]
                    found = await c.search_datasets(base_url=base, q=p.testo, limit=p.limit)
                total = found.get("total_count", 0)
                items = [_slim_socrata_result(x) for x in found.get("results", []) if isinstance(x, dict)]
    except _SOURCE_ERRORS as exc:
        raise _failure(exc) from None
    return {"piattaforma": p.piattaforma, "portale": host, "totale": total, "risultati": items,
            **source_fields(_label(p.piattaforma, host), base, None)}


async def _dettaglio(params: BaseModel) -> dict[str, Any]:
    p: Dettaglio = params  # type: ignore[assignment]
    base, host = _portal(p.piattaforma, p.portale)
    try:
        async with _http() as http:
            if p.piattaforma == "ckan":
                async with CkanClient(client=http) as c:  # type: ignore[arg-type]
                    raw = await c.action("package_show", base_url=base, params={"id": p.id})
                dataset = _slim_package(raw)
                modified = raw.get("metadata_modified")
            elif p.piattaforma == "opendatasoft":
                async with OpenDataSoftClient(client=http) as c:  # type: ignore[arg-type]
                    raw = await c.dataset(p.id, base_url=base)
                dataset = _slim_ods(raw)
                if isinstance(raw.get("fields"), list):
                    dataset["fields"] = [{"name": f.get("name"), "type": f.get("type"), "label": f.get("label")}
                                         for f in raw["fields"] if isinstance(f, dict)]
                modified = dataset.get("modified")
            else:
                async with SocrataClient(client=http) as c:  # type: ignore[arg-type]
                    raw = await c.dataset(p.id, base_url=base)
                dataset = _slim_socrata_view(raw)
                modified = raw.get("rowsUpdatedAt")
    except _SOURCE_ERRORS as exc:
        raise _failure(exc) from None
    return {"piattaforma": p.piattaforma, "portale": host, "dataset": dataset,
            **source_fields(_label(p.piattaforma, host), _page(p.piattaforma, base, p.id), _day(modified))}


async def _righe(params: BaseModel) -> dict[str, Any]:
    p: Righe = params  # type: ignore[assignment]
    base, host = _portal(p.piattaforma, p.portale)
    modified: Any = None
    try:
        async with _http() as http:
            if p.piattaforma == "ckan":
                body: dict[str, Any] = {"resource_id": p.id, "limit": p.limit, "offset": 0}
                if p.testo:
                    body["q"] = p.testo
                async with CkanClient(client=http) as c:  # type: ignore[arg-type]
                    found = await c.action("datastore_search", base_url=base, json_body=body)
                    total, rows = found.get("total"), found.get("records", [])
                    try:  # la data è un di più: se manca, il risultato resta valido
                        meta = await c.action("resource_show", base_url=base, params={"id": p.id})
                        modified = meta.get("last_modified") or meta.get("metadata_modified")
                    except CkanError:
                        pass
                page = f"{base}/api/3/action/resource_show?id={quote(p.id, safe='')}"
            elif p.piattaforma == "opendatasoft":
                where = _ods_search(p.testo) if p.testo else None
                async with OpenDataSoftClient(client=http) as c:  # type: ignore[arg-type]
                    found = await c.records(p.id, base_url=base, where=where, limit=p.limit)
                    total, rows = found.get("total_count"), found.get("results", [])
                    try:
                        meta = await c.dataset(p.id, base_url=base)
                        modified = ((meta.get("metas") or {}).get("default") or {}).get("modified")
                    except OpenDataSoftError:
                        pass
                page = _page(p.piattaforma, base, p.id)
            else:
                async with SocrataClient(client=http) as c:  # type: ignore[arg-type]
                    rows = await c.records(p.id, base_url=base, q=p.testo, limit=p.limit)
                    total = None
                    try:
                        meta = await c.dataset(p.id, base_url=base)
                        modified = meta.get("rowsUpdatedAt")
                    except SocrataError:
                        pass
                page = _page(p.piattaforma, base, p.id)
    except _SOURCE_ERRORS as exc:
        raise _failure(exc) from None
    return {"piattaforma": p.piattaforma, "portale": host, "totale": total, "righe": rows,
            **source_fields(_label(p.piattaforma, host), page, _day(modified))}


def register_tools(registry: ToolRegistry, stack: AsyncExitStack) -> None:
    add_source_tool(
        registry,
        name="cataloghi",
        intro=("Cataloghi di dati aperti su portali CKAN, OpenDataSoft e Socrata: cerca dataset, ne legge la "
               "scheda e le righe. «piattaforma» dice il tipo di portale; «portale» è il suo indirizzo "
               "(se manca, quello predefinito)."),
        operations=[
            Operation("cerca", "Cerca dataset per testo in un portale (al massimo 20 risultati).", Cerca,
                      _cerca),
            Operation("dettaglio", "Scheda di un dataset: titolo, descrizione, risorse o colonne.", Dettaglio,
                      _dettaglio),
            Operation("righe", "Righe di un dataset, con ricerca testuale facoltativa.", Righe, _righe),
        ],
        libraries=["opendata-ckan", "opendata-opendatasoft", "opendata-socrata"],
        accepts_urls=True,
        temi=["dati-aperti"],
    )
