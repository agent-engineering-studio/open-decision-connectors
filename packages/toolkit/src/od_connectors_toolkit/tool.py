"""Uno strumento MCP per fonte: un parametro ``operazione``, schema ``oneOf``, errori in italiano."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any

from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, TextContent, Tool, ToolAnnotations
from pydantic import BaseModel, ValidationError

from od_connectors_toolkit.net import UnsafeAddress
from od_connectors_toolkit.params import ParamReason

__all__ = [
    "MAX_OPERATIONS",
    "TEMI",
    "Operation",
    "SourceUnavailable",
    "ToolRegistry",
    "assert_flat_schema",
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
E_TOOL = "Strumento sconosciuto: «{tool}»."
E_INTERNAL_ADDRESS = "L'indirizzo non può puntare a una rete interna."
E_BAD_RESULT = "Lo strumento ha restituito un risultato non valido."
E_UNREACHABLE = "La fonte non è raggiungibile in questo momento."

_NAME_OPERATION = re.compile(r"^[a-z][a-z_]{2,29}$")
_NAME_TOOL = re.compile(r"^[a-z][a-z_]{1,29}$")
_URL_FIELDS = {"url", "urls", "portale"}
_ECHO_MAX = 40  # nessun testo scelto da chi chiama rientra negli errori oltre questa lunghezza
_DETAILS_MAX = 10
_TOOL_ERROR_MAX = 300


class SourceUnavailable(Exception):
    """Una libreria lo solleva quando la fonte non risponde."""


@dataclass(frozen=True)
class Operation:
    name: str
    summary: str
    params: type[BaseModel]
    run: Callable[[BaseModel], Awaitable[dict[str, Any]]]


# --- schema e descrizione -------------------------------------------------------------------------------

_COMBINATORS = frozenset({"oneOf", "anyOf", "allOf", "$ref", "$defs", "definitions"})


def _inline(node: Any, defs: dict[str, Any], trail: tuple[str, ...] = ()) -> Any:
    """Lo schema senza ``$ref``, ``$defs``, ``allOf``, ``anyOf``, ``oneOf``: i riferimenti sono sostituiti."""
    if isinstance(node, list):
        return [_inline(item, defs, trail) for item in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        ref = node["$ref"]
        key = ref[len("#/$defs/"):] if isinstance(ref, str) and ref.startswith("#/$defs/") else None
        if key is None or key not in defs:
            raise ValueError(f"riferimento non risolvibile nello schema: {ref!r}")
        if key in trail:
            raise ValueError(f"modello ricorsivo nei parametri: {key}")
        target = _inline(defs[key], defs, (*trail, key))
        return {**target, **_inline({k: v for k, v in node.items() if k != "$ref"}, defs, trail)}
    out: dict[str, Any] = {}
    for key, value in node.items():
        if key in ("$defs", "definitions"):
            continue
        if key == "properties" and isinstance(value, dict):
            out[key] = {name: _inline(sub, defs, trail) for name, sub in value.items()}
        else:
            out[key] = _inline(value, defs, trail)
    if "allOf" in out:
        items = out.pop("allOf")
        if len(items) != 1:
            raise ValueError("allOf non ammesso nei parametri")
        out = {**items[0], **out}
    if "anyOf" in out:
        items = [item for item in out.pop("anyOf") if item != {"type": "null"}]
        if len(items) != 1:
            raise ValueError("le unioni di tipi non sono ammesse nei parametri")
        out = {**items[0], **out}
    if "oneOf" in out:
        raise ValueError("oneOf non ammesso nei parametri")
    out.pop("title", None)
    return out


def assert_flat_schema(node: Any) -> None:
    """Solleva ValueError se lo schema contiene oneOf, anyOf, allOf, $ref o $defs a qualunque livello."""
    if isinstance(node, list):
        for item in node:
            assert_flat_schema(item)
    elif isinstance(node, dict):
        for key, value in node.items():
            if key in _COMBINATORS:
                raise ValueError(f"lo schema non può contenere «{key}»")
            if key == "properties" and isinstance(value, dict):
                for sub in value.values():
                    assert_flat_schema(sub)
            else:
                assert_flat_schema(value)


def _quoted(names: Sequence[str]) -> str:
    return ", ".join(f"«{n}»" for n in names)


def tool_schema(operations: Sequence[Operation]) -> dict[str, Any]:
    """Lo schema pubblicato: un oggetto piatto, ``operazione`` e l'unione dei parametri (tutti facoltativi)."""
    merged: dict[str, dict[str, Any]] = {}
    users: dict[str, list[str]] = {}
    required_in: dict[str, list[str]] = {}
    for operation in operations:
        raw = operation.params.model_json_schema()
        schema = _inline(raw, raw.get("$defs", {}))
        for pname, prop in schema.get("properties", {}).items():
            description = prop.pop("description", "")
            prop.pop("default", None)
            if pname in merged and merged[pname]["core"] != prop:
                raise ValueError(f"il parametro «{pname}» ha tipi diversi in operazioni diverse")
            entry = merged.setdefault(pname, {"core": prop, "description": ""})
            entry["description"] = entry["description"] or description
            users.setdefault(pname, []).append(operation.name)
            if pname in schema.get("required", []):
                required_in.setdefault(pname, []).append(operation.name)
    properties: dict[str, Any] = {
        "operazione": {
            "type": "string", "enum": [o.name for o in operations],
            "description": "L'operazione da eseguire.",
        }
    }
    for pname, entry in merged.items():
        text = f"(solo per {_quoted(users[pname])})"
        if pname in required_in:
            text += f" Obbligatorio per {_quoted(required_in[pname])}."
        if entry["description"]:
            text += f" {entry['description']}"
        properties[pname] = {**entry["core"], "description": text}
    schema = {"type": "object", "properties": properties, "required": ["operazione"],
              "additionalProperties": False}
    assert_flat_schema(schema)
    return schema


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


def _clean(value: object, limit: int) -> str:
    """Una riga senza caratteri di controllo né di direzione, al massimo ``limit`` caratteri."""
    text = "".join(ch if ch.isprintable() else (" " if ch.isspace() else "") for ch in str(value))
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit] + "…"


def _short(value: object) -> str:
    return _clean(value, _ECHO_MAX)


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
                cause = err.get("ctx", {}).get("error")
                if isinstance(cause, ParamReason):  # solo i motivi fissi di params.py
                    reason = _clean(cause, _ECHO_MAX * 5)
            details.append(D_INVALID.format(campo=campo, motivo=reason))
    return "; ".join(details[:_DETAILS_MAX])


# --- registro e registrazione ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Entry:
    tool: Tool
    handler: Callable[[dict[str, Any]], Awaitable[CallToolResult]]


class ToolRegistry:
    """Le definizioni degli strumenti e i loro gestori: il server MCP pubblico (di basso livello) li serve."""

    def __init__(self) -> None:
        self._entries: dict[str, _Entry] = {}
        self._startup: list[Callable[[], Awaitable[None]]] = []

    def on_startup(self, hook: Callable[[], Awaitable[None]]) -> None:
        """Un lavoro da avviare in background quando il server parte (ad esempio scaldare una cache)."""
        self._startup.append(hook)

    def startup_hooks(self) -> tuple[Callable[[], Awaitable[None]], ...]:
        return tuple(self._startup)

    def add(self, tool: Tool, handler: Callable[[dict[str, Any]], Awaitable[CallToolResult]]) -> None:
        if tool.name in self._entries:
            raise ValueError(f"strumento già registrato: {tool.name}")
        self._entries[tool.name] = _Entry(tool, handler)

    def names(self) -> list[str]:
        return sorted(self._entries)

    def list_tools(self) -> list[Tool]:
        return [self._entries[name].tool for name in sorted(self._entries)]

    async def call_tool(self, name: str, arguments: dict[str, Any] | None) -> CallToolResult:
        entry = self._entries.get(name)
        if entry is None:
            return _error(E_TOOL.format(tool=_short(name)))
        return await entry.handler(arguments or {})


def add_source_tool(
    registry: ToolRegistry,
    *,
    name: str,
    intro: str,
    operations: Sequence[Operation],
    libraries: Sequence[str],
    accepts_urls: bool,
    temi: Sequence[str],
) -> None:
    """Registra nel ``registry`` lo strumento di una fonte."""
    operations = list(operations)
    _check_definition(name, operations, libraries, accepts_urls, temi)
    if name in registry.names():
        raise ValueError(f"strumento già registrato: {name}")
    by_name = {o.name: o for o in operations}
    names = ", ".join(by_name)
    schema = tool_schema(operations)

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
            return _error(_clean(exc, _TOOL_ERROR_MAX))
        except UnsafeAddress:
            return _error(E_INTERNAL_ADDRESS)
        except Exception as exc:
            # Solo strumento, operazione e tipo: mai il testo dell'eccezione né gli argomenti.
            log.warning("Fonte non raggiungibile: strumento=%s operazione=%s errore=%s",
                        name, operation.name, type(exc).__name__)
            return _error(E_UNREACHABLE)
        try:
            if not isinstance(result, dict) or not result.get("source_label"):
                raise ValueError("senza source_label")
            text = json.dumps(result, ensure_ascii=False, default=str, allow_nan=False)
            structured = json.loads(text)
        except (ValueError, TypeError) as exc:
            # Un difetto dello strumento: mai il testo dell'eccezione (potrebbe contenere dati), solo il tipo.
            log.warning("Risultato non valido: strumento=%s operazione=%s errore=%s",
                        name, operation.name, type(exc).__name__)
            return _error(E_BAD_RESULT)
        return CallToolResult(content=[TextContent(type="text", text=text)], structured_content=structured)

    registry.add(
        Tool(
            name=name,
            description=tool_description(intro, operations),
            input_schema=schema,
            annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True),
            _meta={"source": name, "libraries": list(libraries), "accepts_urls": accepts_urls,
                   "temi": list(temi)},
        ),
        handler,
    )
