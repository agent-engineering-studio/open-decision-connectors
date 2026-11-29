import pytest
from pydantic import BaseModel, ValidationError

from od_connectors_toolkit import CodComune, CodiceIstat, Lat, Limit, Lon, PublicUrl, Testo


def reason(tp, value):
    class M(BaseModel):
        v: tp

    with pytest.raises(ValidationError) as info:
        M(v=value)
    err = info.value.errors()[0]
    assert err["type"] == "value_error"
    return str(err["ctx"]["error"])


def ok(tp, value):
    class M(BaseModel):
        v: tp

    return M(v=value).v


R_COMUNE = "serve il codice ISTAT del comune (6 cifre)"
R_ISTAT = "serve un codice ISTAT di regione (2 cifre), provincia (3) o comune (6)"
R_URL = "serve un indirizzo http(s) assoluto senza credenziali"
R_TESTO = "serve un testo da 1 a 500 caratteri"


def test_cod_comune():
    assert ok(CodComune, " 072006 ") == "072006"
    for bad in ["7200", "0720061", "07200A", 72006, None, ""]:
        assert reason(CodComune, bad) == R_COMUNE


@pytest.mark.parametrize("good", ["16", "072", "072006"])
def test_codice_istat_good(good):
    assert ok(CodiceIstat, good) == good


@pytest.mark.parametrize("bad", ["7", "1234", "0720061", "07200A", 16])
def test_codice_istat_bad(bad):
    assert reason(CodiceIstat, bad) == R_ISTAT


def test_lat_lon():
    assert ok(Lat, 41.1) == 41.1 and ok(Lat, -90) == -90.0 and ok(Lon, 180) == 180.0
    for bad in [90.1, -91, float("nan"), True, "41"]:
        assert reason(Lat, bad) == "la latitudine va da -90 a 90"
    for bad in [180.1, -181, float("inf"), False, "9"]:
        assert reason(Lon, bad) == "la longitudine va da -180 a 180"


def test_public_url_good():
    assert ok(PublicUrl, "https://dati.comune.bari.it") == "https://dati.comune.bari.it"
    assert ok(PublicUrl, "http://e.it:8080/x?y=1") == "http://e.it:8080/x?y=1"


@pytest.mark.parametrize(
    "bad",
    ["file:///etc/passwd", "ftp://e.it", "/relativo", "https://u:p@e.it", "javascript:alert(1)",
     "https://", "https://e.it:abc", "https://e.it/" + "a" * 2048, "https://e .it", 5],
)
def test_public_url_bad(bad):
    assert reason(PublicUrl, bad) == R_URL


def test_testo():
    assert ok(Testo, "  acqua ") == "acqua"
    assert ok(Testo, "a" * 500) == "a" * 500
    for bad in ["", "   ", "a" * 501, 3]:
        assert reason(Testo, bad) == R_TESTO


def test_limit():
    class M(BaseModel):
        limit: Limit(20, 5)

    assert M().limit == 5 and M(limit=20).limit == 20
    for bad in [0, 21, True, "3", 2.5]:
        with pytest.raises(ValidationError) as info:
            M(limit=bad)
        assert str(info.value.errors()[0]["ctx"]["error"]) == "il limite va da 1 a 20"


def test_limit_rejects_inconsistent_definition():
    with pytest.raises(ValueError):
        Limit(10, 11)


R_INTERNAL = "l'indirizzo non può puntare a una rete interna"


@pytest.mark.parametrize("bad", [
    "http://127.0.0.1:8000/mcp", "http://localhost/", "http://api.localhost/", "http://[::1]/",
    "http://169.254.169.254/latest/meta-data", "http://10.0.0.5/", "http://172.16.3.4/", "http://192.168.1.1/",
    "http://0x7f.1/", "http://2130706433/", "http://017700000001/", "http://127.1/", "http://0.0.0.0/",
    "http://[fd00::1]/", "http://[fe80::1]/", "http://[::ffff:127.0.0.1]/", "http://224.0.0.1/",
    "http://240.0.0.1/", "http://100.64.0.1/", "http://redis/", "http://db.internal/", "http://stampante.local/",
    "http://localhost./",
])
def test_public_url_refuses_internal_hosts(bad):
    assert reason(PublicUrl, bad) == R_INTERNAL


def test_public_url_accepts_public_addresses():
    assert ok(PublicUrl, "https://8.8.8.8/x") == "https://8.8.8.8/x"
    assert ok(PublicUrl, "https://[2606:4700:4700::1111]/") == "https://[2606:4700:4700::1111]/"


@pytest.mark.parametrize("bad", ["http://１２７.０.０.１/", "http://127。0。0。1/", "http://ＬＯＣＡＬＨＯＳＴ/"])
def test_public_url_normalises_the_host_before_checking(bad):
    assert reason(PublicUrl, bad) == R_INTERNAL


@pytest.mark.parametrize("bad", ["٠٧٢٠٠٦", "０７２００６", "07200٦"])  # cifre arabo-indiche, a larghezza piena
def test_cod_comune_refuses_non_ascii_digits(bad):
    assert reason(CodComune, bad) == R_COMUNE
    assert reason(CodiceIstat, bad) == R_ISTAT


@pytest.mark.parametrize("bad", ["١٦", "٠٧٢"])
def test_codice_istat_refuses_non_ascii_digits(bad):
    assert reason(CodiceIstat, bad) == R_ISTAT
