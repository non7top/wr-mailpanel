from relayd.common.settings import Settings


def test_relay_identity_settings_have_no_hardcoded_defaults(monkeypatch):
    monkeypatch.delenv("RELAY_IP", raising=False)
    monkeypatch.delenv("RELAY_HOSTNAME", raising=False)
    s = Settings()
    assert s.relay_ip == ""
    assert s.relay_hostname == ""


def test_settings_load_reads_toml_and_allows_env_override(tmp_path, monkeypatch):
    cfg = tmp_path / "relayd.toml"
    cfg.write_text(
        '[relayd]\nrelay_ip = "192.0.2.10"\nrelay_hostname = "mail.example.test"\ndefault_cap = 30\n'
    )
    token_file = tmp_path / "mailu.token"
    token_file.write_text("secret-from-file\n")

    monkeypatch.setenv("RELAY_CONFIG", str(cfg))
    monkeypatch.setenv("RELAY_HOSTNAME", "override.example.test")
    monkeypatch.setenv("MAILU_API_TOKEN_FILE", str(token_file))

    s = Settings.load()
    assert s.relay_ip == "192.0.2.10"
    assert s.relay_hostname == "override.example.test"
    assert s.default_cap == 30
    assert s.mailu_token == "secret-from-file"
