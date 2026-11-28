"""Uno strumento MCP per fonte: un parametro ``operazione``, schema ``oneOf``, errori in italiano."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.mcpserver.utilities.func_metadata import ArgModelBase, FuncMetadata
from mcp.types import CallToolResult, TextContent
from pydantic import BaseModel, ConfigDict, ValidationError

__all__ = [
    "MAX_OPERATIONS",
    "TEMI",
    "Operation",
    "SourceUnavailable",
    "add_source_tool",
    "tool_description",
    "tool_schema",
]

log = logging.getLogger("od_connectors_toolkit")

MAX_OPERATIONS = 3
TEMI = ("dati-aperti", "popolazione", "finanza-pubblica", "investimenti", "ambiente", "territorio",
        "mobilita", "servizi")

E_OPERATION = "Operazione sconosciuta: «{operazione}». Operazioni di {tool}: {elenco}."
E_PARAMS = "Parametri non validi per l'operazione «{operazione}»: {dettagli}."
D_MISSING = "manca «{campo}»"
D_EXTRA = "«{campo}» non è previsto"
D_INVALID = "«{campo}» non è valido: {motivo}"
E_UNREACHABLE = "La fonte non è raggiungibile in questo momento."

_NAME_OPERATION = re.compile(r"^[a-z][a-z_]{2,29}$")
_NAME_TOOL = re.compile(r"^[a-z][a-z_]{1,29}$")
_URL_FIELDS = {"url", "urls", "portale"}
_ECHO_MAX = 40  # nessun testo scelto da chi chiama rientra negli errori oltre questa lunghezza
_DETAILS_MAX = 10


class SourceUnavailable(Exception):
    """Una libreria lo solleva quando la fonte non risponde."""


@dataclass(frozen=True)
class Operation:
    name: str
    summary: str
    params: type[BaseModel]
    run: Callable[[BaseModel], Awaitable[dict[str, Any]]]


# --- schema e descrizione -------------------------------------------------------------------------------


def tool_schema(operations: Sequence[Operation]) -> dict[str, Any]:
    """Lo schema pubblicato: una forma per operazione, scelta dal valore di ``operazione``."""
    variants = []
    for operation in operations:
        schema = operation.params.model_json_schema()
        properties = {"operazione": {"const": operation.name}, **schema.get("properties", {})}
        variant: dict[str, Any] = {
            "type": "object",
            "properties": properties,
            "required": ["operazione", *schema.get("required", [])],
            "additionalProperties": False,
        }
        if "$defs" in schema:
            variant["$defs"] = schema["$defs"]
        variants.append(variant)
    return {"type": "object", "oneOf": variants, "required": ["operazione"]}


def tool_description(intro: str, operations: Sequence[Operation]) -> str:
    lines = [intro, "Operazioni:", *(f"- {o.name}: {o.summary}" for o in operations)]
    return "\n".join(lines)


# --- controllo delle definizioni ------------------------------------------------------------------------


def _check_definition(
    name: str, operations: Sequence[Operation], libraries: Sequence[str], accepts_urls: bool,
    temi: Sequence[str],
) -> None:
    if not isinstance(name, str) or not _NAME_TOOL.fullmatch(name):
        raise ValueError(f"nome dello strumento non valido: {name!r}")
    if not 1 <= len(operations) <= MAX_OPERATIONS:
        raise ValueError(f"{name}: servono da 1 a {MAX_OPERATIONS} operazioni, non {len(operations)}")
    if len({o.name for o in operations}) != len(operations):
        raise ValueError(f"{name}: due operazioni con lo stesso nome")
    for o in operations:
        if not _NAME_OPERATION.fullmatch(o.name):
            raise ValueError(f"{name}: nome di operazione non valido: {o.name!r}")
        if not 1 <= len(o.summary) <= 120 or "\n" in o.summary:
            raise ValueError(f"{name}.{o.name}: il riassunto è una riga di 1-120 caratteri")
        if o.params.model_config.get("extra") != "forbid":
            raise ValueError(f"{name}.{o.name}: il modello dei parametri vuole extra='forbid'")
        fields = o.params.model_fields
        if "operazione" in fields:
            raise ValueError(f"{name}.{o.name}: «operazione» non può essere un parametro")
        takes_url = any(
            f in _URL_FIELDS or f.endswith(("_url", "_urls")) for f in fields
        )
        if takes_url and not accepts_urls:
            raise ValueError(f"{name}.{o.name}: ha un parametro-indirizzo, serve accepts_urls=True")
    if not libraries:
        raise ValueError(f"{name}: serve almeno una libreria")
    if not temi:
        raise ValueError(f"{name}: serve almeno un tema")
    if len(set(temi)) != len(temi):
        raise ValueError(f"{name}: temi duplicati")
    unknown = [t for t in temi if t not in TEMI]
    if unknown:
        raise ValueError(f"{name}: temi fuori dall'elenco: {unknown}")


# --- validazione dei parametri --------------------------------------------------------------------------


def _short(value: object) -> str:
    text = " ".join(str(value).split())
    return text if len(text) <= _ECHO_MAX else text[:_ECHO_MAX] + "…"


def _error(message: str) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=message)], is_error=True)


def _details(operation: Operation, exc: ValidationError) -> str:
    order = {name: i for i, name in enumerate(operation.params.model_fields)}
    ranked = []
    for index, err in enumerate(exc.errors()):
        field = err["loc"][0] if err["loc"] else ""
        ranked.append((order.get(field, len(order)), index, field, err))
    details: list[str] = []
    for _, _, field, err in sorted(ranked, key=lambda r: r[:2]):
        campo = _short(field)
        if err["type"] == "missing":
            details.append(D_MISSING.format(campo=campo))
        elif err["type"] == "extra_forbidden":
            details.append(D_EXTRA.format(campo=campo))
        else:
            reason = "valore non ammesso"
            if err["type"] == "value_error":
                reason = str(err.get("ctx", {}).get("error", reason))
            details.append(D_INVALID.format(campo=campo, motivo=reason))
    return "; ".join(details[:_DETAILS_MAX])


# --- registrazione --------------------------------------------------------------------------------------


class _RawArguments(ArgModelBase):
    """Gli argomenti grezzi: la validazione vera la fa il toolkit, operazione per operazione."""

    model_config = ConfigDict(extra="allow")

    def model_dump_one_level(self) -> dict[str, Any]:
        return {"raw": dict(self.model_extra or {})}


def _publish_schema(server: MCPServer[Any], name: str, schema: dict[str, Any]) -> None:
    """Unico accesso a un attributo privato di mcp (2.3): ``server._tool_manager``.

    mcp 2.3 non ha un modo pubblico di dichiarare lo schema d'ingresso di uno strumento già registrato né
    di farsi passare gli argomenti grezzi: lo schema si deriva dalla firma della funzione. Qui si sostituisce
    lo schema pubblicato (``parameters``) e il modello degli argomenti (``fn_metadata``) dello strumento
    appena registrato. ``test_listed_schema_is_one_of`` fallisce rumorosamente se un aggiornamento di mcp
    cambia questo punto.
    """
    tool = server._tool_manager.get_tool(name)  # noqa: SLF001
    if tool is None:
        raise RuntimeError(f"strumento {name!r} non registrato")
    tool.parameters = schema
    tool.fn_metadata = FuncMetadata(arg_model=_RawArguments)


def add_source_tool(
    server: MCPServer[Any],
    *,
    name: str,
    intro: str,
    operations: Sequence[Operation],
    libraries: Sequence[str],
    accepts_urls: bool,
    temi: Sequence[str],
) -> None:
    """Registra su ``server`` lo strumento di una fonte."""
    operations = list(operations)
    _check_definition(name, operations, libraries, accepts_urls, temi)
    by_name = {o.name: o for o in operations}
    names = ", ".join(by_name)

    async def handler(raw: dict[str, Any]) -> CallToolResult:
        requested = raw.get("operazione", "")
        operation = by_name.get(requested) if isinstance(requested, str) else None
        if operation is None:
            shown = _short(requested) if isinstance(requested, str) else ""
            return _error(E_OPERATION.format(operazione=shown, tool=name, elenco=names))
        arguments = {k: v for k, v in raw.items() if k != "operazione"}
        try:
            params = operation.params.model_validate(arguments)
        except ValidationError as exc:
            return _error(E_PARAMS.format(operazione=operation.name, dettagli=_details(operation, exc)))
        try:
            result = await operation.run(params)
        except ToolError as exc:
            return _error(str(exc))
        except Exception as exc:
            # Solo strumento, operazione e tipo: mai il testo dell'eccezione né gli argomenti.
            log.warning("Fonte non raggiungibile: strumento=%s operazione=%s errore=%s",
                        name, operation.name, type(exc).__name__)
            return _error(E_UNREACHABLE)
        if not isinstance(result, dict) or not result.get("source_label"):
            raise RuntimeError(f"{name}.{operation.name}: il risultato non ha «source_label»")
        text = json.dumps(result, ensure_ascii=False, default=str)
        return CallToolResult(content=[TextContent(type="text", text=text)], structured_content=result)

    async def registered(**raw: Any) -> CallToolResult:
        return await handler(raw["raw"])

    server.add_tool(
        registered,
        name=name,
        description=tool_description(intro, operations),
        meta={"source": name, "libraries": list(libraries), "accepts_urls": accepts_urls, "temi": list(temi)},
    )
    _publish_schema(server, name, tool_schema(operations))
