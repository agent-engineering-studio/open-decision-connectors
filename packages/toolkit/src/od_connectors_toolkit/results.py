"""Campi di provenienza comuni a ogni risultato."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from urllib.parse import urlsplit

__all__ = ["source_fields"]


def _http_url(url: str | None) -> str | None:
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return None
    if parts.scheme in ("http", "https") and parts.hostname and not parts.username and not parts.password:
        return url.strip()
    return None


def _iso_date(value: str) -> str | None:
    try:
        return date.fromisoformat(value.strip()).isoformat()
    except ValueError:
        pass
    try:
        return datetime.fromisoformat(value.strip()).date().isoformat()
    except ValueError:
        return None


def source_fields(label: str, url: str | None = None, measured_at: date | str | None = None) -> dict[str, Any]:
    """``source_label``, ``source_url`` (http(s) assoluto o ``None``) e ``measured_at`` (data ISO valida o ``None``)."""
    if isinstance(measured_at, datetime):
        measured: str | None = measured_at.date().isoformat()
    elif isinstance(measured_at, date):
        measured = measured_at.isoformat()
    elif isinstance(measured_at, str):
        measured = _iso_date(measured_at)
    else:
        measured = None
    return {"source_label": label, "source_url": _http_url(url), "measured_at": measured}
