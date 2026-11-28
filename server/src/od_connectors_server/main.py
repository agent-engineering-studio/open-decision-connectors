"""Il comando ``od-connectors``."""

from __future__ import annotations

import logging

import uvicorn

from od_connectors_server.app import build_app
from od_connectors_server.environment import drop_empty_env
from od_connectors_server.registry import load_registrars
from od_connectors_server.settings import settings_from_env


# Registri del server e del suo ambiente: gli unici i cui messaggi si lasciano interi.
OWN_LOGGERS = ("od_connectors_server", "od_connectors_toolkit", "uvicorn")
_previous_factory = logging.getLogRecordFactory()


def _own(name: str) -> bool:
    return any(name == own or name.startswith(own + ".") for own in OWN_LOGGERS)


def _redacting_factory(*args, **kwargs) -> logging.LogRecord:
    """Dei registri delle librerie restano nome, livello e tipo dell'eccezione: testo e argomenti no.

    Le librerie scrivono negli avvisi indirizzi, query, coordinate e frammenti di risposta, cioè gli argomenti scelti
    da chi chiama. Si interviene alla nascita del record, a qualunque livello e per qualunque gestore.
    """
    record = _previous_factory(*args, **kwargs)
    if not _own(record.name):
        kind = record.exc_info[0].__name__ if record.exc_info and record.exc_info[0] else None
        record.msg = "evento della libreria" + (f": errore={kind}" if kind else "")
        record.args = ()
        record.exc_info = None
        record.exc_text = None
        record.stack_info = None
    return record


def configure_logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # Le librerie (e httpx) scrivono gli argomenti di chi chiama; nei log restano solo strumento, operazione,
    # esito e tipo dell'eccezione.
    logging.setLogRecordFactory(_redacting_factory)
    for noisy in ("httpx", "httpcore"):  # inoltre niente rumore: una riga per richiesta
        logging.getLogger(noisy).setLevel(logging.WARNING)


def main() -> None:
    configure_logging()
    drop_empty_env()  # prima di importare le librerie: una variabile vuota cancellerebbe i loro predefiniti
    try:
        settings = settings_from_env()
    except ValueError as exc:
        raise SystemExit(f"Configurazione non valida: {exc}") from None
    app = build_app(load_registrars(), token=settings.token)
    # Uvicorn chiude con SIGTERM/SIGINT: esegue la chiusura del lifespan (risorse degli strumenti) e esce
    # con codice non zero se l'avvio fallisce (strumenti non conformi). Oltre ``max_connections`` risponde 503.
    uvicorn.run(app, host=settings.host, port=settings.port, timeout_graceful_shutdown=10,
                limit_concurrency=settings.max_connections, timeout_keep_alive=5)
