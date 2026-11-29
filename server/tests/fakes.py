"""Strumenti finti: due conformi (alfa, beta) e le varianti non conformi di «gamma»."""

from __future__ import annotations

from contextlib import AsyncExitStack
from typing import Any

from mcp.types import CallToolResult, Tool
from od_connectors_toolkit import Operation, PublicUrl, ToolRegistry, add_source_tool, safe_client, source_fields
from pydantic import BaseModel, ConfigDict

closed: list[str] = []


class Eco(BaseModel):
    model_config = ConfigDict(extra="forbid")
    testo: str


class Niente(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Leggi(BaseModel):
    model_config = ConfigDict(extra="forbid")
    portale: PublicUrl


async def _eco(params: BaseModel) -> dict[str, Any]:
    return {"testo": params.testo, **source_fields("Alfa", "https://alfa.esempio.it/1")}  # type: ignore[attr-defined]


async def _rotto(params: BaseModel) -> dict[str, Any]:
    raise RuntimeError("guasto")


async def _leggi(params: BaseModel) -> dict[str, Any]:
    return {"ok": True, **source_fields("Beta", "https://beta.esempio.it/1")}


def register_alfa(registry: ToolRegistry, stack: AsyncExitStack) -> None:
    add_source_tool(
        registry, name="alfa", intro="Fonte alfa.",
        operations=[Operation("eco", "Ripete il testo.", Eco, _eco),
                    Operation("rotto", "Fallisce sempre.", Niente, _rotto)],
        libraries=["opendata-alfa"], accepts_urls=False, temi=["servizi"],
    )


def register_beta(registry: ToolRegistry, stack: AsyncExitStack) -> None:
    async def close() -> None:
        closed.append("beta")

    stack.push_async_callback(close)
    add_source_tool(
        registry, name="beta", intro="Fonte beta.",
        operations=[Operation("leggi", "Legge un portale.", Leggi, _leggi)],
        libraries=["opendata-beta"], accepts_urls=True, temi=["dati-aperti"],
    )


FAKES = {"alfa": register_alfa, "beta": register_beta}


async def _noop(arguments: dict[str, Any]) -> CallToolResult:
    return CallToolResult(content=[])


def _flat(operations: list[str], properties: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "type": "object", "required": ["operazione"], "additionalProperties": False,
        "properties": {"operazione": {"type": "string", "enum": operations}, **(properties or {})},
    }


def _gamma(registry: ToolRegistry, *, schema: dict[str, Any] | None = None, **meta_changes: Any) -> None:
    """Registra «gamma» a mano con metadati conformi, poi li altera (``None`` toglie la chiave)."""
    meta: dict[str, Any] = {"source": "gamma", "libraries": ["opendata-gamma"], "accepts_urls": False,
                            "temi": ["servizi"]}
    for key, value in meta_changes.items():
        if value is None:
            meta.pop(key, None)
        else:
            meta[key] = value
    registry.add(
        Tool(name="gamma", description="Fonte gamma.", input_schema=schema or _flat(["uno"]), _meta=meta),
        _noop,
    )


def add_nonconforming(registry: ToolRegistry, kind: str) -> None:
    match kind:
        case "senza_source":
            _gamma(registry, source=None)
        case "source_diverso":
            _gamma(registry, source="altro")
        case "senza_accepts_urls":
            _gamma(registry, accepts_urls=None)
        case "senza_libraries":
            _gamma(registry, libraries=None)
        case "schema_piatto":
            _gamma(registry, schema={"type": "object", "properties": {"testo": {"type": "string"}}})
        case "quattro_operazioni":
            _gamma(registry, schema=_flat(["uno", "due", "tre", "quattro"]))
        case "url_non_dichiarato":
            _gamma(registry, schema=_flat(["uno"], {"feed_url": {"type": "string"}}))
        case "senza_temi":
            _gamma(registry, temi=None)
        case "tema_sconosciuto":
            _gamma(registry, temi=["cucina"])
        case "extra_meta":
            _gamma(registry, qualunque=1)
        case _:
            raise ValueError(kind)


def register_gamma_senza_accepts_urls(registry: ToolRegistry, stack: AsyncExitStack) -> None:
    add_nonconforming(registry, "senza_accepts_urls")


target: dict[str, Any] = {}  # «port»: la porta dell'ascoltatore del test


async def _scarica(params: BaseModel) -> dict[str, Any]:
    async def resolve(host: str, port: int) -> list[str]:
        return ["127.0.0.1"]

    async with safe_client(_resolver=resolve, _exempt={"127.0.0.1"}) as client:
        response = await client.get(f"http://dati.esempio.it:{target['port']}/api?q={params.portale}")  # type: ignore[attr-defined]
    return {"stato": response.status_code, **source_fields("Delta", "https://delta.esempio.it/1")}


def register_delta(registry: ToolRegistry, stack: AsyncExitStack) -> None:
    add_source_tool(
        registry, name="delta", intro="Fonte delta.",
        operations=[Operation("scarica", "Scarica dal portale.", Leggi, _scarica)],
        libraries=["opendata-delta"], accepts_urls=True, temi=["servizi"],
    )


def register_eta_extra(registry: ToolRegistry, stack: AsyncExitStack) -> None:
    """Registra anche «eta», che nessuno ha dichiarato."""
    register_alfa(registry, stack)
    add_source_tool(
        registry, name="eta", intro="Non prevista.",
        operations=[Operation("eco", "Ripete.", Eco, _eco)],
        libraries=["opendata-eta"], accepts_urls=False, temi=["servizi"],
    )
