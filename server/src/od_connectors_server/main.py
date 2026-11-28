"""Il comando ``od-connectors``."""

from __future__ import annotations

import logging

import uvicorn

from od_connectors_server.app import build_app
from od_connectors_server.environment import drop_empty_env
from od_connectors_server.registry import load_registrars
from od_connectors_server.settings import settings_from_env


def configure_logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # httpx scrive a livello INFO l'indirizzo completo di ogni richiesta, query compresa: sono gli argomenti
    # scelti da chi chiama. Nei log restano solo strumento, operazione, esito e tipo dell'eccezione.
    for noisy in ("httpx", "httpcore"):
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
