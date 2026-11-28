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
