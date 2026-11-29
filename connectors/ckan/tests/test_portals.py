"""Tests for the regional CKAN portals registry."""

from __future__ import annotations

from opendata_ckan.portals import get_portal


# ── Portali ─────────────────────────────────────────────────────────


def test_portal_registry() -> None:
    p = get_portal("puglia")
    assert p is not None
    assert p.base_url == "https://dati.puglia.it"
    assert get_portal("inesistente") is None
