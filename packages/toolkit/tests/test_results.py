from datetime import date, datetime

import pytest

from od_connectors_toolkit import source_fields


def test_relative_url_becomes_none_and_date_is_iso():
    assert source_fields("L", "/rel", date(2026, 11, 1)) == {
        "source_label": "L",
        "source_url": None,
        "measured_at": "2026-11-01",
    }


def test_absolute_url_is_kept_and_string_date_passes():
    assert source_fields("L", "https://e.it/x", "2026-11-01") == {
        "source_label": "L",
        "source_url": "https://e.it/x",
        "measured_at": "2026-11-01",
    }


def test_datetime_is_reduced_to_its_day():
    assert source_fields("L", None, datetime(2026, 11, 1, 10, 30))["measured_at"] == "2026-11-01"


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://e.it", "javascript:alert(1)", "", "https://"])
def test_non_http_urls_become_none(url):
    assert source_fields("L", url)["source_url"] is None


def test_defaults_are_none():
    assert source_fields("L") == {"source_label": "L", "source_url": None, "measured_at": None}


@pytest.mark.parametrize("url", ["https://u:p@e.it/x", "https://user@e.it/"])
def test_urls_with_credentials_become_none(url):
    assert source_fields("L", url)["source_url"] is None


@pytest.mark.parametrize("bad", ["ieri", "2026-13-01", "01/11/2026", ""])
def test_invalid_measured_at_becomes_none(bad):
    assert source_fields("L", None, bad)["measured_at"] is None


def test_iso_datetime_string_becomes_its_day():
    assert source_fields("L", None, "2024-05-01T10:00:00")["measured_at"] == "2024-05-01"
