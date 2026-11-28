"""Tests for the GTFS stops parser."""

from __future__ import annotations

import io
import zipfile

import httpx
import pytest

from opendata_gtfs import GtfsFeedError, parse_stops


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


# ── archivi ostili: controllati prima di leggere ──────────────────────────


def _zip(files: dict[str, bytes | str], compression: int = zipfile.ZIP_DEFLATED) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


STOPS = "stop_id,stop_name,stop_lat,stop_lon\nS1,Stazione,40.80,16.92\n"


def test_zip_bomb_is_refused_before_reading() -> None:
    # 40 MiB di zeri: pochi KB compressi, oltre il tetto per voce.
    bomb = _zip({"stops.txt": b"stop_id,stop_name,stop_lat,stop_lon\n" + b"0" * (40 * 1024 * 1024)})
    assert len(bomb) < 100_000
    with pytest.raises(GtfsFeedError, match="troppo grande"):
        parse_stops(bomb)


def test_total_uncompressed_size_is_limited() -> None:
    feed = _zip({"stops.txt": STOPS, "a.txt": b"x" * 600, "b.txt": b"x" * 600})
    with pytest.raises(GtfsFeedError, match="decompresso"):
        parse_stops(feed, max_total_bytes=1000)


def test_entry_count_is_limited() -> None:
    feed = _zip({"stops.txt": STOPS, **{f"f{i}.txt": b"x" for i in range(20)}})
    with pytest.raises(GtfsFeedError, match="troppi file"):
        parse_stops(feed, max_entries=10)


@pytest.mark.parametrize("name", ["../evil.txt", "a/../../evil.txt", "/etc/passwd", "..\\evil.txt", "C:/x.txt"])
def test_path_traversal_names_are_refused(name) -> None:
    feed = _zip({"stops.txt": STOPS, name: b"x"})
    with pytest.raises(GtfsFeedError, match="nome di file"):
        parse_stops(feed)


def test_entry_cap_also_holds_while_streaming() -> None:
    # il tetto in lettura vale anche se la dimensione dichiarata fosse falsa: lo provo sul lettore
    from opendata_gtfs.parser import _Capped

    reader = _Capped(io.BytesIO(b"x" * 100), 10)
    with pytest.raises(GtfsFeedError):
        reader.read(100)


def test_only_stops_txt_is_read() -> None:
    feed = _zip({"bus_stops.txt": STOPS, "stops.txt": "stop_id,stop_name,stop_lat,stop_lon\nZ,Z,1,2\n"})
    assert [s.stop_id for s in parse_stops(feed)] == ["Z"]
    assert [s.stop_id for s in parse_stops(_zip({"feed/stops.txt": STOPS}))] == ["S1"]
    assert parse_stops(_zip({"a/b/stops.txt": STOPS})) == []


def test_not_a_zip_is_refused() -> None:
    with pytest.raises(GtfsFeedError, match="ZIP"):
        parse_stops(b"<html>non sono uno zip</html>")


def test_out_of_range_and_nan_coordinates_are_skipped() -> None:
    rows = "stop_id,stop_name,stop_lat,stop_lon\nA,a,nan,1\nB,b,91,1\nC,c,1,181\nD,d,41,16\n"
    assert [s.stop_id for s in parse_stops(_zip({"stops.txt": rows}))] == ["D"]


async def test_fetch_stops_uses_the_given_client(httpx_mock) -> None:
    from opendata_gtfs import fetch_stops

    httpx_mock.add_response(url="https://example.org/f.zip", content=_gtfs_zip())
    async with httpx.AsyncClient() as client:
        stops = await fetch_stops("https://example.org/f.zip", client=client)
    assert len(stops) == 2
