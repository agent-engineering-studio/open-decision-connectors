import logging
from typing import Any

import httpx
import pytest
from mcp import Client
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import UnexpectedToolError
from pydantic import BaseModel, ConfigDict

from od_connectors_toolkit import (
    MAX_OPERATIONS,
    TEMI,
    CodComune,
    Limit,
    Operation,
    PublicUrl,
    Testo,
    add_source_tool,
    source_fields,
    tool_description,
    tool_schema,
)


class Cerca(BaseModel):
    model_config = ConfigDict(extra="forbid")
    testo: Testo
    limit: Limit(20, 5)


class Dettaglio(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str


class Numero(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cod_comune: CodComune


class Altra(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ConPortale(BaseModel):
    model_config = ConfigDict(extra="forbid")
    portale: PublicUrl


class Permissivo(BaseModel):
    x: str


class ConOperazione(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operazione: str


calls: list[tuple[str, Any]] = []


def make_run(name: str, result: dict[str, Any] | None = None):
    async def run(params: BaseModel) -> dict[str, Any]:
        calls.append((name, params))
        return result if result is not None else {"n": 1, **source_fields("Prova", "https://e.it/x")}

    return run


def op(name: str, params: type[BaseModel], summary: str | None = None, **kw: Any) -> Operation:
    return Operation(name, name.capitalize() + "." if summary is None else summary, params, kw.get("run") or make_run(name))


OPS = [
    op("cerca", Cerca, "Cerca."),
    op("dettaglio", Dettaglio, "Dettaglio."),
    op("numero", Numero, "Il numero."),
]
ALTRA = op("altra", Altra)
OP_CON_PORTALE = op("portale", ConPortale)

DEFAULTS: dict[str, Any] = dict(
    name="prova", intro="Fonte di prova.", operations=OPS, libraries=["opendata-prova"],
    accepts_urls=False, temi=["servizi"],
)


def build(**over: Any) -> MCPServer:
    server = MCPServer("test")
    add_source_tool(server, **{**DEFAULTS, **over})
    return server


@pytest.fixture(autouse=True)
def _clear_calls():
    calls.clear()


async def call(server: MCPServer, args: dict[str, Any], name: str = "prova"):
    async with Client(server) as client:
        return await client.call_tool(name, args)


async def test_listed_schema_is_one_of():
    """Guardia dell'unico accesso a un attributo privato di mcp (vedi ``_publish_schema``)."""
    tool = (await build().list_tools())[0]
    assert tool.input_schema["type"] == "object"
    assert tool.input_schema["required"] == ["operazione"]
    assert [v["properties"]["operazione"]["const"] for v in tool.input_schema["oneOf"]] == [
        "cerca", "dettaglio", "numero"]
    assert all(v["additionalProperties"] is False for v in tool.input_schema["oneOf"])
    assert tool.input_schema == tool_schema(OPS)


def test_schema_shape_per_operation():
    cerca = tool_schema(OPS)["oneOf"][0]
    assert cerca["required"] == ["operazione", "testo"]
    assert set(cerca["properties"]) == {"operazione", "testo", "limit"}
    assert cerca["properties"]["limit"]["maximum"] == 20


def test_description_lists_operations():
    assert tool_description("Fonte di prova.", OPS) == (
        "Fonte di prova.\nOperazioni:\n- cerca: Cerca.\n- dettaglio: Dettaglio.\n- numero: Il numero.")


async def test_meta():
    tool = (await build().list_tools())[0]
    assert tool.meta == {
        "source": "prova", "libraries": ["opendata-prova"], "accepts_urls": False, "temi": ["servizi"]}
    assert tool.description == tool_description("Fonte di prova.", OPS)
    assert tool.name == "prova"


async def test_call_runs_the_operation():
    result = await call(build(), {"operazione": "cerca", "testo": " acqua "})
    assert not result.is_error
    assert result.structured_content["n"] == 1
    assert result.structured_content["source_label"] == "Prova"
    [(name, params)] = calls
    assert name == "cerca" and params.testo == "acqua" and params.limit == 5


@pytest.mark.parametrize("args, message", [
    ({"operazione": "cancella"}, "Operazione sconosciuta: «cancella». Operazioni di prova: cerca, dettaglio, numero."),
    ({}, "Operazione sconosciuta: «». Operazioni di prova: cerca, dettaglio, numero."),
    ({"operazione": "cerca"}, "Parametri non validi per l'operazione «cerca»: manca «testo»."),
    ({"operazione": "cerca", "testo": "x", "id": "1"},
     "Parametri non validi per l'operazione «cerca»: «id» non è previsto."),
    ({"operazione": "cerca", "testo": "x", "limit": 21},
     "Parametri non validi per l'operazione «cerca»: «limit» non è valido: il limite va da 1 a 20."),
    ({"operazione": "cerca", "testo": "x", "limit": True},
     "Parametri non validi per l'operazione «cerca»: «limit» non è valido: il limite va da 1 a 20."),
    ({"operazione": "numero", "cod_comune": "7200"},
     "Parametri non validi per l'operazione «numero»: «cod_comune» non è valido: "
     "serve il codice ISTAT del comune (6 cifre)."),
    ({"operazione": "dettaglio", "id": 5},
     "Parametri non validi per l'operazione «dettaglio»: «id» non è valido: valore non ammesso."),
    ({"operazione": "cerca", "limit": 0, "extra": 1},
     "Parametri non validi per l'operazione «cerca»: manca «testo»; «limit» non è valido: "
     "il limite va da 1 a 20; «extra» non è previsto."),
    ({"operazione": ["x"]}, "Operazione sconosciuta: «». Operazioni di prova: cerca, dettaglio, numero."),
])
async def test_wrong_params_are_rejected_before_the_source(args, message):
    result = await call(build(), args)
    assert result.is_error
    assert result.content[0].text == message
    assert calls == []


async def test_unknown_operation_never_runs():
    result = await call(build(), {"operazione": "cancella", "testo": "x"})
    assert result.is_error and calls == []


async def test_error_text_is_bounded():
    huge = "A" * 5000
    unknown = await call(build(), {"operazione": huge})
    extra = await call(build(), {"operazione": "dettaglio", "id": "1", huge: 1})
    assert len(unknown.content[0].text) < 300 and huge not in unknown.content[0].text
    assert len(extra.content[0].text) < 300 and huge not in extra.content[0].text


async def test_source_failure_is_a_fixed_message(caplog):
    async def boom(params):
        raise httpx.ConnectError("host interno 10.0.0.1")

    server = build(operations=[op("cerca", Cerca, "Cerca.", run=boom)])
    with caplog.at_level(logging.WARNING, logger="od_connectors_toolkit"):
        result = await call(server, {"operazione": "cerca", "testo": "acqua"})
    assert result.is_error
    assert result.content[0].text == "La fonte non è raggiungibile in questo momento."
    assert "10.0.0.1" not in caplog.text and "acqua" not in caplog.text and "ConnectError" in caplog.text
    assert "prova" in caplog.text and "cerca" in caplog.text


async def test_tool_error_passes_through_unchanged():
    from mcp.server.mcpserver.exceptions import ToolError

    async def refuse(params):
        raise ToolError("Nessun risultato per questo codice.")

    server = build(operations=[op("cerca", Cerca, "Cerca.", run=refuse)])
    result = await call(server, {"operazione": "cerca", "testo": "x"})
    assert result.is_error and result.content[0].text == "Nessun risultato per questo codice."


@pytest.mark.parametrize("bad", [
    {"operations": []}, {"operations": OPS + [OPS[0]]}, {"operations": OPS + [ALTRA]},
    {"name": "Prova"}, {"name": "p"}, {"libraries": []},
    {"operations": [OP_CON_PORTALE], "accepts_urls": False},
    {"temi": []}, {"temi": ["rischi"]}, {"temi": ["servizi", "servizi"]},
    {"operations": [op("cerca", Permissivo)]},
    {"operations": [op("cerca", ConOperazione)]},
    {"operations": [op("Cerca", Altra)]},
    {"operations": [op("cerca", Altra, "")]},
    {"operations": [op("cerca", Altra, "x" * 121)]},
])
def test_bad_definitions_are_rejected(bad):
    with pytest.raises(ValueError):
        build(**bad)


def test_max_operations_is_three_and_temi_are_the_closed_eight():
    assert MAX_OPERATIONS == 3
    assert TEMI == ("dati-aperti", "popolazione", "finanza-pubblica", "investimenti", "ambiente", "territorio",
                    "mobilita", "servizi")


def test_url_parameters_need_accepts_urls():
    build(operations=[OP_CON_PORTALE], accepts_urls=True)


async def test_result_without_source_label_is_a_bug():
    server = build(operations=[op("cerca", Cerca, "Cerca.", run=make_run("cerca", {"n": 1}))])
    with pytest.raises(UnexpectedToolError) as info:
        await server.call_tool("prova", {"operazione": "cerca", "testo": "x"})
    assert isinstance(info.value.__cause__, RuntimeError)
