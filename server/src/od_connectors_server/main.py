"""Il comando ``od-connectors``."""

from __future__ import annotations

import logging

import uvicorn

from od_connectors_server.app import build_app
from od_connectors_server.registry import load_registrars
from od_connectors_server.settings import settings_from_env


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = settings_from_env()
    app = build_app(load_registrars(), token=settings.token)
    # Uvicorn chiude con SIGTERM/SIGINT: esegue la chiusura del lifespan (risorse degli strumenti) e esce
    # con codice non zero se l'avvio fallisce (strumenti non conformi).
    uvicorn.run(app, host=settings.host, port=settings.port, timeout_graceful_shutdown=10)
