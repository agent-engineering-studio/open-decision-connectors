from od_connectors_server.settings import Settings, settings_from_env


def test_reads_port_and_token():
    assert settings_from_env({"OD_CONNECTORS_PORT": "9000", "OD_CONNECTORS_TOKEN": "t"}) == Settings(
        port=9000, token="t")


def test_empty_token_is_none():
    assert settings_from_env({"OD_CONNECTORS_TOKEN": ""}).token is None


def test_defaults():
    assert settings_from_env({}) == Settings()


def test_host():
    assert settings_from_env({"OD_CONNECTORS_HOST": "127.0.0.1"}).host == "127.0.0.1"


def test_blank_token_is_none():
    assert settings_from_env({"OD_CONNECTORS_TOKEN": "   "}).token is None


def test_token_is_trimmed():
    assert settings_from_env({"OD_CONNECTORS_TOKEN": " abc \n"}).token == "abc"


def test_bad_port_has_an_italian_message():
    import pytest

    with pytest.raises(ValueError, match="OD_CONNECTORS_PORT deve essere un numero di porta"):
        settings_from_env({"OD_CONNECTORS_PORT": "otto"})


def test_limits():
    assert settings_from_env({}).max_connections == 100
    assert settings_from_env({"OD_CONNECTORS_MAX_CONNECTIONS": "20"}).max_connections == 20
