"""Tests for the Overpass health helpers."""

from __future__ import annotations


# ── OSM Overpass — presìdi sanitari (lente Sanità) ──────────────────


async def test_overpass_health_counts(monkeypatch) -> None:
    from opendata_osm import client as osm

    async def fake_post(query: str, **_kw):
        # ospedali (+ acuti via emergency) + ambulatori + studi medici
        assert '"amenity"="hospital"' in query
        assert '"emergency"="yes"' in query
        assert '"amenity"="clinic"' in query
        assert '"amenity"="doctors"' in query
        # 4 categorie (ospedali, ospedali_acuti, ambulatori, studi_medici) + totale, in ordine
        return [
            {"type": "count", "tags": {"total": "2"}},  # ospedali
            {"type": "count", "tags": {"total": "1"}},  # ospedali_acuti
            {"type": "count", "tags": {"total": "2"}},  # ambulatori
            {"type": "count", "tags": {"total": "3"}},  # studi_medici
            {"type": "count", "tags": {"total": "6"}},  # totale
        ]

    monkeypatch.setattr(osm, "overpass_post", fake_post)
    out = await osm.overpass_health_counts(bbox=(40.69, 16.78, 40.86, 17.03))
    assert out == {
        "ospedali": 2, "ospedali_acuti": 1, "ambulatori": 2, "studi_medici": 3, "totale": 6,
    }


async def test_nearest_hospital_picks_closest(monkeypatch) -> None:
    from opendata_osm import client as osm

    async def fake_post(query: str, **_kw):
        assert '"amenity"="hospital"' in query
        return [
            {"type": "node", "lat": 41.2, "lon": 16.9, "tags": {"name": "Ospedale Lontano"}},
            {"type": "node", "lat": 40.9, "lon": 16.9, "tags": {"name": "Ospedale Vicino"}},
            {"type": "way", "center": {"lat": 40.95, "lon": 16.95}, "tags": {}},  # senza nome
        ]

    monkeypatch.setattr(osm, "overpass_post", fake_post)
    nh = await osm.nearest_hospital(40.8, 16.9)
    assert nh is not None
    assert nh["nome"] == "Ospedale Vicino"   # il più vicino in linea d'aria
    assert 0 < nh["dist_linea_km"] < 20


async def test_nearest_hospital_none_when_empty(monkeypatch) -> None:
    from opendata_osm import client as osm

    async def empty(query: str, **_kw):
        return []

    monkeypatch.setattr(osm, "overpass_post", empty)
    assert await osm.nearest_hospital(40.8, 16.9) is None
