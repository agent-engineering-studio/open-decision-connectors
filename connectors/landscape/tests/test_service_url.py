"""``service_url`` di ``landscape_service_status``: l'indirizzo che l'adattatore interroga."""

from __future__ import annotations

from opendata_landscape import landscape_service_status, puglia, sardegna


def test_service_status_has_service_url() -> None:
    assert landscape_service_status(regione="Regione Puglia")["service_url"].startswith("https://")
    assert landscape_service_status(regione="Molise")["service_url"] is None


def test_service_url_is_the_one_the_adapter_queries() -> None:
    assert landscape_service_status(regione="Puglia")["service_url"] == puglia.PPTR_IDENTIFY_URL
    assert landscape_service_status(provider="sardegna")["service_url"] == sardegna.WFS_URL


def test_service_url_follows_the_operator_setting(monkeypatch) -> None:
    monkeypatch.setattr(puglia, "PPTR_IDENTIFY_URL", "https://gis.esempio.it/identify")
    assert landscape_service_status(regione="Puglia")["service_url"] == "https://gis.esempio.it/identify"


def test_uncovered_region_has_no_service_url() -> None:
    assert landscape_service_status(regione=None)["service_url"] is None
