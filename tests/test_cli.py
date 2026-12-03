from rpol_scrape import cli


def write_cookie(cfg, text="uid=U; read=R; tz=-6"):
    cfg.cookie_file.write_text(text)
    cfg.cookie_file.chmod(0o600)


def test_status_before_and_after(cfg, site, jar, capsys):
    write_cookie(cfg)
    base = ["--game", "1", "--data-dir", str(cfg.data_dir), "--cookie-file", str(cfg.cookie_file), "--delay", "0"]
    assert cli.cmd_status(cfg) == 0
    assert "not created yet" in capsys.readouterr().out
    assert cli.cmd_run(cfg, cli._parser().parse_args(base + ["run"])) == 0
    cli.cmd_status(cfg)
    out = capsys.readouterr().out
    assert "public-list" in out and "1-test-game" in out


def test_run_without_cookie_file_or_read_cookie(cfg, site, capsys):
    a = cli._parser().parse_args(["--game", "1", "run"])
    assert cli.cmd_run(cfg, a) == 2
    write_cookie(cfg, "uid=U")
    assert cli.cmd_run(cfg, a) == 2
    out = capsys.readouterr().out
    assert "missing cookie file" in out and "read" in out and "U" not in out.replace("uid", "")


def test_main_unknown_game_name_without_cookie_file_fails_cleanly(capsys):
    assert cli.main(["--game", "abc", "status"]) == 2
    assert "missing cookie file" in capsys.readouterr().out


def test_base_url_comes_from_the_environment_and_only_rpol_or_loopback_is_accepted(monkeypatch):
    from rpol_scrape import config
    monkeypatch.setenv("RPOL_BASE_URL", "http://127.0.0.1:8123/")
    assert config.from_env("1").base_url == "http://127.0.0.1:8123"
    monkeypatch.setenv("RPOL_BASE_URL", "https://example.com")
    import pytest
    with pytest.raises(config.ConfigError):
        config.from_env("1")
