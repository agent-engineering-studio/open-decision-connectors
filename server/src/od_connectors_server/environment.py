"""Variabili d'ambiente vuote: valgono come non impostate."""

from __future__ import annotations

import os
from collections.abc import MutableMapping

# Dove «vuoto» ha un significato proprio: ``SDMX_PERSISTENT_CACHE_DIR=`` spegne la cache su disco di ``statistiche``.
KEEP_EMPTY = frozenset({"SDMX_PERSISTENT_CACHE_DIR"})


def drop_empty_env(env: MutableMapping[str, str] = os.environ) -> None:
    """Toglie dall'ambiente le variabili vuote (o di soli spazi).

    Le librerie leggono i loro indirizzi con ``os.getenv(nome, predefinito)`` o con pydantic: una variabile presente ma
    vuota (per esempio ``${X:-}`` in un compose, o ``docker run -e X=``) vincerebbe sul predefinito e lascerebbe, per
    dire, ``cataloghi`` senza portale. Va chiamata prima di importare le librerie. Fanno eccezione i nomi in
    ``KEEP_EMPTY``.
    """
    for name in [n for n, v in env.items() if not v.strip() and n not in KEEP_EMPTY]:
        del env[name]
