"""Impostazioni dall'ambiente: ``OD_CONNECTORS_HOST``, ``_PORT``, ``_TOKEN``, ``_MAX_CONNECTIONS``."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    host: str = "0.0.0.0"
    port: int = 8080
    token: str | None = None
    max_connections: int = 100


def _int(env: Mapping[str, str], key: str, default: int, what: str) -> int:
    raw = (env.get(key) or "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        raise ValueError(f"{key} deve essere {what}") from None


def settings_from_env(env: Mapping[str, str] = os.environ) -> Settings:
    defaults = Settings()
    return Settings(
        host=(env.get("OD_CONNECTORS_HOST") or "").strip() or defaults.host,
        port=_int(env, "OD_CONNECTORS_PORT", defaults.port, "un numero di porta"),
        token=(env.get("OD_CONNECTORS_TOKEN") or "").strip() or None,
        max_connections=_int(env, "OD_CONNECTORS_MAX_CONNECTIONS", defaults.max_connections,
                             "un numero intero"),
    )
