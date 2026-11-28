"""Impostazioni dall'ambiente: ``OD_CONNECTORS_HOST``, ``OD_CONNECTORS_PORT``, ``OD_CONNECTORS_TOKEN``."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    host: str = "0.0.0.0"
    port: int = 8080
    token: str | None = None


def settings_from_env(env: Mapping[str, str] = os.environ) -> Settings:
    defaults = Settings()
    return Settings(
        host=env.get("OD_CONNECTORS_HOST") or defaults.host,
        port=int(env.get("OD_CONNECTORS_PORT") or defaults.port),
        token=env.get("OD_CONNECTORS_TOKEN") or None,
    )
