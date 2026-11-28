"""Strumenti finti: due conformi (alfa, beta) e le varianti non conformi di «gamma»."""

from __future__ import annotations

from contextlib import AsyncExitStack
from typing import Any

from mcp.server.mcpserver import MCPServer
from od_connectors_toolkit import Operation, PublicUrl, add_source_tool, source_fields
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


def register_alfa(server: MCPServer[Any], stack: AsyncExitStack) -> None:
    add_source_tool(
        server, name="alfa", intro="Fonte alfa.",
        operations=[Operation("eco", "Ripete il testo.", Eco, _eco),
                    Operation("rotto", "Fallisce sempre.", Niente, _rotto)],
        libraries=["opendata-alfa"], accepts_urls=False, temi=["servizi"],
    )


def register_beta(server: MCPServer[Any], stack: AsyncExitStack) -> None:
    async def close() -> None:
        closed.append("beta")

    stack.push_async_callback(close)
    add_source_tool(
        server, name="beta", intro="Fonte beta.",
        operations=[Operation("leggi", "Legge un portale.", Leggi, _leggi)],
        libraries=["opendata-beta"], accepts_urls=True, temi=["dati-aperti"],
    )


FAKES = {"alfa": register_alfa, "beta": register_beta}


def _gamma(server: MCPServer[Any], *, operations: int = 1, url: bool = False, **meta_changes: Any) -> None:
    """Registra «gamma» in modo conforme, poi ne altera i metadati (``None`` toglie la chiave)."""
    names = ["uno", "due", "tre"]
    params = Leggi if url else Niente
    add_source_tool(
        server, name="gamma", intro="Fonte gamma.",
        operations=[Operation(n, "Operazione.", params, _leggi) for n in names[:operations]],
        libraries=["opendata-gamma"], accepts_urls=url, temi=["servizi"],
    )
    tool = server._tool_manager.get_tool("gamma")  # noqa: SLF001 (solo nei test)
    for key, value in meta_changes.items():
        if value is None:
            tool.meta.pop(key, None)
        else:
            tool.meta[key] = value


def add_nonconforming(server: MCPServer[Any], kind: str) -> None:
    match kind:
        case "senza_source":
            _gamma(server, source=None)
        case "source_diverso":
            _gamma(server, source="altro")
        case "senza_accepts_urls":
            _gamma(server, accepts_urls=None)
        case "senza_libraries":
            _gamma(server, libraries=None)
        case "schema_piatto":
            async def gamma(testo: str = "") -> str:
                return testo

            server.add_tool(gamma, name="gamma", description="Piatto.", meta={
                "source": "gamma", "libraries": ["opendata-gamma"], "accepts_urls": False,
                "temi": ["servizi"]})
        case "quattro_operazioni":
            _gamma(server, operations=3)
            tool = server._tool_manager.get_tool("gamma")  # noqa: SLF001
            tool.parameters["oneOf"].append(dict(tool.parameters["oneOf"][0]))
        case "url_non_dichiarato":
            _gamma(server, url=True, accepts_urls=False)
            tool = server._tool_manager.get_tool("gamma")  # noqa: SLF001
            tool.parameters["oneOf"][0]["properties"] = {
                "operazione": {"const": "uno"}, "feed_url": {"type": "string"}}
        case "senza_temi":
            _gamma(server, temi=None)
        case "tema_sconosciuto":
            _gamma(server, temi=["cucina"])
        case "extra_meta":
            _gamma(server, qualunque=1)
        case _:
            raise ValueError(kind)


def register_gamma_senza_accepts_urls(server: MCPServer[Any], stack: AsyncExitStack) -> None:
    add_nonconforming(server, "senza_accepts_urls")
