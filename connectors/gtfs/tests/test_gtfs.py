"""Tests for the GTFS stops parser."""

from __future__ import annotations

import io
import zipfile

from opendata_gtfs import parse_stops


# ── GTFS ────────────────────────────────────────────────────────────


def _gtfs_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "stops.txt",
            "stop_id,stop_name,stop_lat,stop_lon\n"
            "S1,Stazione,40.80,16.92\n"
            "S2,Piazza,40.79,16.93\n"
            "BAD,NoCoord,,\n",
        )
    return buf.getvalue()


def test_parse_stops_skips_invalid() -> None:
    stops = parse_stops(_gtfs_zip())
    assert len(stops) == 2
    assert stops[0].stop_id == "S1"
    assert stops[0].lat == 40.80


def test_parse_stops_empty_without_stops_file() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("agency.txt", "agency_id\nA1\n")
    assert parse_stops(buf.getvalue()) == []


async def test_fetch_stops_downloads_and_parses(httpx_mock) -> None:
    from opendata_gtfs import fetch_stops

    httpx_mock.add_response(url="https://example.org/gtfs.zip", content=_gtfs_zip())
    stops = await fetch_stops("https://example.org/gtfs.zip")
    assert [s.stop_id for s in stops] == ["S1", "S2"]
