import enum
import json
import logging
from typing import Any

from datetime import date

import httpx
import pytest
from pydantic import BaseModel, ConfigDict, field_validator

from od_connectors_toolkit import (
    MAX_OPERATIONS,
    TEMI,
    CodComune,
    Limit,
    Operation,
    PublicUrl,
    Testo,
    ToolRegistry,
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


def build(**over: Any) -> ToolRegistry:
    registry = ToolRegistry()
    add_source_tool(registry, **{**DEFAULTS, **over})
    return registry


@pytest.fixture(autouse=True)
def _clear_calls():
    calls.clear()


async def call(registry: ToolRegistry, args: dict[str, Any], name: str = "prova"):
    return await registry.call_tool(name, args)


FORBIDDEN = {"oneOf", "anyOf", "allOf", "$ref", "$defs", "definitions"}


def keywords(node: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "properties" and isinstance(value, dict):
                for sub in value.values():
                    found |= keywords(sub)
            else:
                found.add(key)
                found |= keywords(value)
    elif isinstance(node, list):
        for item in node:
            found |= keywords(item)
    return found


def test_listed_schema_is_flat():
    [tool] = build().list_tools()
    schema = tool.input_schema
    assert schema == tool_schema(OPS)
    assert schema["type"] == "object" and schema["required"] == ["operazione"]
    assert schema["additionalProperties"] is False
    assert schema["properties"]["operazione"]["enum"] == ["cerca", "dettaglio", "numero"]
    assert not keywords(schema) & FORBIDDEN


def test_schema_unions_parameters_all_optional():
    properties = tool_schema(OPS)["properties"]
    assert set(properties) == {"operazione", "testo", "limit", "id", "cod_comune"}
    assert properties["testo"]["description"].startswith("(solo per «cerca»)")
    assert properties["id"]["description"].startswith("(solo per «dettaglio»)")
    assert properties["limit"]["maximum"] == 20 and "default" not in properties["limit"]
    assert tool_schema(OPS)["required"] == ["operazione"]


class Colore(enum.Enum):
    rosso = "rosso"
    blu = "blu"


class Punto(BaseModel):
    x: int
    y: int


class Complessa(BaseModel):
    model_config = ConfigDict(extra="forbid")
    colore: Colore
    punto: Punto
    facoltativo: str | None = None
    altri: list[Punto] = []


def test_enums_and_nested_models_are_inlined_and_valid():
    schema = tool_schema([op("complessa", Complessa)])
    assert not keywords(schema) & FORBIDDEN
    props = schema["properties"]
    assert props["colore"]["enum"] == ["rosso", "blu"]
    assert props["punto"]["properties"]["x"]["type"] == "integer"
    assert props["facoltativo"]["type"] == "string"
    assert props["altri"]["items"]["properties"]["y"]["type"] == "integer"
    jsonschema = pytest.importorskip("jsonschema")
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.validate({"operazione": "complessa", "colore": "blu", "punto": {"x": 1, "y": 2}}, schema)


class ConLimitDiverso(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limit: Limit(50, 10)


class IdNumerico(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int


def test_same_parameter_with_different_types_is_refused():
    with pytest.raises(ValueError, match="«id»"):
        build(operations=[op("uno", Dettaglio), op("due", IdNumerico)])


def test_same_parameter_with_the_same_type_is_shared():
    props = tool_schema([op("uno", Dettaglio), op("due", Dettaglio)])["properties"]
    assert props["id"]["description"].startswith("(solo per «uno», «due»)")
    assert props["id"]["description"].count("Obbligatorio per «uno», «due»") == 1


class Ricorsiva(BaseModel):
    model_config = ConfigDict(extra="forbid")
    albero: "Nodo"


class Nodo(BaseModel):
    figli: list["Nodo"] = []


class Unione(BaseModel):
    model_config = ConfigDict(extra="forbid")
    x: int | str


@pytest.mark.parametrize("model", [Ricorsiva, Unione])
def test_unrepresentable_parameters_are_refused(model):
    Ricorsiva.model_rebuild()
    with pytest.raises(ValueError):
        tool_schema([op("cerca", model)])


def test_duplicate_tool_name_is_refused():
    registry = build()
    with pytest.raises(ValueError, match="prova"):
        add_source_tool(registry, **DEFAULTS)
    assert len(registry.list_tools()) == 1


def test_annotations_are_read_only_open_world():
    [tool] = build().list_tools()
    assert tool.annotations.read_only_hint is True and tool.annotations.open_world_hint is True


async def test_unknown_tool():
    result = await call(build(), {}, name="altro")
    assert result.is_error and result.content[0].text == "Strumento sconosciuto: «altro»."


def test_description_lists_operations():
    assert tool_description("Fonte di prova.", OPS) == (
        "Fonte di prova.\nOperazioni:\n- cerca: Cerca.\n- dettaglio: Dettaglio.\n- numero: Il numero.")


async def test_meta():
    tool = build().list_tools()[0]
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


async def test_tool_error_passes_through_cleaned_and_capped():
    from mcp.server.mcpserver.exceptions import ToolError

    async def refuse(params):
        raise ToolError("Nessun risultato per questo codice.")

    async def hostile(params):
        raise ToolError("ok\u202e\x00\ninvertito " + "z" * 5000)

    server = build(operations=[op("cerca", Cerca, "Cerca.", run=refuse)])
    result = await call(server, {"operazione": "cerca", "testo": "x"})
    assert result.is_error and result.content[0].text == "Nessun risultato per questo codice."
    server = build(operations=[op("cerca", Cerca, "Cerca.", run=hostile)])
    text = (await call(server, {"operazione": "cerca", "testo": "x"})).content[0].text
    assert text.startswith("ok invertito z") and len(text) <= 301
    assert "\u202e" not in text and "\x00" not in text and "\n" not in text


async def test_control_and_bidi_characters_are_stripped_from_echoed_names():
    result = await call(build(), {"operazione": "ca\u202ecer\x00ca"})
    assert result.content[0].text.startswith("Operazione sconosciuta: «cacerca».")
    result = await call(build(), {"operazione": "dettaglio", "id": "1", "ca\u202e\x1bmpo": 1})
    assert "«campo» non è previsto" in result.content[0].text


class ConValidatoreEsterno(BaseModel):
    model_config = ConfigDict(extra="forbid")
    chiave: str

    @field_validator("chiave")
    @classmethod
    def _check(cls, value: str) -> str:
        raise ValueError(f"valore interno {value} http://u:p@10.0.0.1/")


async def test_foreign_validator_text_is_never_echoed():
    server = build(operations=[op("cerca", ConValidatoreEsterno)])
    result = await call(server, {"operazione": "cerca", "chiave": "SECRETVALUE"})
    assert result.content[0].text == (
        "Parametri non validi per l'operazione «cerca»: «chiave» non è valido: valore non ammesso.")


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
    result = await server.call_tool("prova", {"operazione": "cerca", "testo": "x"})
    assert result.is_error
    assert result.content[0].text == "Lo strumento ha restituito un risultato non valido."


@pytest.mark.parametrize("bad", [{"source_label": "P", "n": float("nan")}, {"source_label": "P", (1, 2): 3}])
async def test_unserialisable_result_is_a_bug_with_a_fixed_message(bad, caplog):
    server = build(operations=[op("cerca", Cerca, "Cerca.", run=make_run("cerca", bad))])
    with caplog.at_level(logging.WARNING, logger="od_connectors_toolkit"):
        result = await call(server, {"operazione": "cerca", "testo": "x"})
    assert result.is_error and result.content[0].text == "Lo strumento ha restituito un risultato non valido."
    assert "prova" in caplog.text and "cerca" in caplog.text


async def test_structured_content_equals_the_text():
    server = build(operations=[op("cerca", Cerca, "Cerca.", run=make_run("cerca", {
        1: "uno", "source_label": "P", "d": date(2026, 11, 1)}))])
    result = await call(server, {"operazione": "cerca", "testo": "x"})
    assert result.structured_content == json.loads(result.content[0].text)
    assert result.structured_content["1"] == "uno" and result.structured_content["d"] == "2026-11-01"


def test_startup_hooks_are_kept_in_order():
    registry = ToolRegistry()

    async def first(): ...
    async def second(): ...

    assert registry.startup_hooks() == ()
    registry.on_startup(first)
    registry.on_startup(second)
    assert registry.startup_hooks() == (first, second)
