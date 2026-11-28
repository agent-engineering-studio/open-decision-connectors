"""Tipi dei parametri, ciascuno col proprio motivo d'errore (in italiano).

Il motivo è il testo di un ``ParamReason`` sollevato dal validatore: il toolkit riporta nel messaggio D_INVALID
solo questo (testo fisso, mai il valore ricevuto); qualunque altro ``ValueError`` diventa «valore non ammesso».
Un valore di tipo sbagliato (un numero al posto di un testo, ...) dà lo stesso motivo.
"""

from __future__ import annotations

import math
import re
from typing import Annotated, Any
from urllib.parse import urlsplit

from pydantic import BeforeValidator, Field

from od_connectors_toolkit.net import is_internal_host

__all__ = ["ParamReason", "CodComune", "CodiceIstat", "Lat", "Lon", "PublicUrl", "Testo", "Limit"]



class ParamReason(ValueError):
    """L'unico errore di validazione il cui testo può comparire nei messaggi: un motivo fisso, scritto qui."""


_COD_COMUNE = re.compile(r"[0-9]{6}", re.ASCII)
_CODICE_ISTAT = re.compile(r"[0-9]{2}|[0-9]{3}|[0-9]{6}", re.ASCII)


def _stripped(value: Any, reason: str) -> str:
    if not isinstance(value, str):
        raise ParamReason(reason)
    return value.strip()


def _cod_comune(value: Any) -> str:
    reason = "serve il codice ISTAT del comune (6 cifre)"
    text = _stripped(value, reason)
    if not _COD_COMUNE.fullmatch(text):
        raise ParamReason(reason)
    return text


def _codice_istat(value: Any) -> str:
    reason = "serve un codice ISTAT di regione (2 cifre), provincia (3) o comune (6)"
    text = _stripped(value, reason)
    if not _CODICE_ISTAT.fullmatch(text):
        raise ParamReason(reason)
    return text


def _number(value: Any, low: float, high: float, reason: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ParamReason(reason)
    if not math.isfinite(value) or not low <= value <= high:
        raise ParamReason(reason)
    return float(value)


def _lat(value: Any) -> float:
    return _number(value, -90, 90, "la latitudine va da -90 a 90")


def _lon(value: Any) -> float:
    return _number(value, -180, 180, "la longitudine va da -180 a 180")


def _public_url(value: Any) -> str:
    reason = "serve un indirizzo http(s) assoluto senza credenziali"
    text = _stripped(value, reason)
    if len(text) > 2048 or any(c.isspace() or ord(c) < 32 for c in text):
        raise ParamReason(reason)
    try:
        parts = urlsplit(text)
        host = parts.hostname
        parts.port  # noqa: B018 - una porta non numerica solleva ValueError
    except ValueError:
        raise ParamReason(reason) from None
    if parts.scheme not in ("http", "https") or not host or parts.username or parts.password:
        raise ParamReason(reason)
    if is_internal_host(host):
        raise ParamReason("l'indirizzo non può puntare a una rete interna")
    return text


def _testo(value: Any) -> str:
    reason = "serve un testo da 1 a 500 caratteri"
    text = _stripped(value, reason)
    if not 1 <= len(text) <= 500:
        raise ParamReason(reason)
    return text


CodComune = Annotated[str, Field(pattern=r"^[0-9]{6}$"), BeforeValidator(_cod_comune)]
CodiceIstat = Annotated[str, Field(pattern=r"^(?:[0-9]{2}|[0-9]{3}|[0-9]{6})$"), BeforeValidator(_codice_istat)]
Lat = Annotated[float, Field(ge=-90, le=90), BeforeValidator(_lat)]
Lon = Annotated[float, Field(ge=-180, le=180), BeforeValidator(_lon)]
PublicUrl = Annotated[str, Field(max_length=2048), BeforeValidator(_public_url)]
Testo = Annotated[str, Field(min_length=1, max_length=500), BeforeValidator(_testo)]


def Limit(maximum: int, default: int) -> Any:  # noqa: N802 - si usa come un tipo: ``limit: Limit(20, 5)``
    """Un intero da 1 a ``maximum`` (mai un booleano), con il suo valore predefinito."""
    if isinstance(maximum, bool) or not isinstance(maximum, int) or maximum < 1:
        raise ValueError("maximum deve essere un intero positivo")
    if isinstance(default, bool) or not isinstance(default, int) or not 1 <= default <= maximum:
        raise ValueError("default deve essere un intero tra 1 e maximum")
    reason = f"il limite va da 1 a {maximum}"

    def check(value: Any) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= maximum:
            raise ParamReason(reason)
        return value

    return Annotated[int, Field(ge=1, le=maximum, default=default), BeforeValidator(check)]
