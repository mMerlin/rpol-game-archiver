import os
import stat

import pytest

from rpol_scrape import config, login

COOKIES = [
    {"name": "uid", "value": "SECRET-UID", "domain": ".rpol.net"},
    {"name": "read", "value": "SECRET-READ", "domain": ".rpol.net"},
    {"name": "tz", "value": "-6", "domain": ".rpol.net"},
    {"name": "uid", "value": "OTHER-SITE", "domain": "example.com"},
]


def test_pick_cookies_only_needed_names_for_the_site():
    assert login.pick_cookies(COOKIES) == {"uid": "SECRET-UID", "read": "SECRET-READ"}
    assert login.pick_cookies(COOKIES[2:]) == {}


def test_write_cookie_file_modes_and_content(tmp_path):
    p = tmp_path / "cfg" / "cookie.txt"
    login.write_cookie_file(p, {"uid": "U1", "read": "R1"}, "Agent/1")
    assert p.read_text().strip() == "uid=U1; read=R1"
    assert stat.S_IMODE(p.stat().st_mode) == 0o600 and stat.S_IMODE(p.parent.stat().st_mode) == 0o700
    assert (p.parent / "user-agent.txt").read_text().strip() == "Agent/1"
    assert not list(p.parent.glob("*.tmp"))


def test_user_agent_file_is_used_unless_env_overrides(tmp_path, monkeypatch):
    p = tmp_path / "cookie.txt"
    login.write_cookie_file(p, {"uid": "U", "read": "R"}, "Browser/9")
    assert config.from_env(None, cookie_file=p).user_agent == "Browser/9"
    monkeypatch.setenv("RPOL_UA", "Forced/1")
    assert config.from_env(None, cookie_file=p).user_agent == "Forced/1"


def test_find_chrome_order_and_override(tmp_path):
    class R:  # flatpak info result
        returncode = 0
    cmd, prof = login.find_chrome({}, which=lambda n: "/x/" + n if n == "flatpak" else None, run=lambda *a, **k: R)
    assert cmd == ["flatpak", "run", "com.google.Chrome"] and ".var/app/com.google.Chrome" in str(prof)
    cmd, prof = login.find_chrome({}, which=lambda n: "/x/" + n if n == "chromium" else None)
    assert cmd == ["chromium"] and str(prof).endswith("rpol-scrape/browser-profile")
    cmd, _ = login.find_chrome({"RPOL_CHROME": "my chrome --flag"}, which=lambda n: None)
    assert cmd == ["my", "chrome", "--flag"]
    with pytest.raises(login.LoginError):
        login.find_chrome({}, which=lambda n: None)


def run_flow(cfg, site, monkeypatch, answers, cookie_batches, verified=True):
    logs, asked = [], iter(answers)
    # the fake site is on loopback, so the browser would hold its cookies for that host
    batches = iter([[dict(c, domain="127.0.0.1" if c["domain"] == ".rpol.net" else c["domain"]) for c in b]
                    for b in cookie_batches])
    monkeypatch.setattr(login, "read_cookies", lambda ws: next(batches))
    monkeypatch.setattr(login, "check_logged_in", lambda *a: verified)
    monkeypatch.setattr(login, "debug_version", lambda port, timeout=2.0: None)
    started = []
    rc = login.login(cfg, port=5555, chrome=(["fakechrome"], cfg.data_dir / "profile"),
                     ask=lambda p: next(asked), log=logs.append,
                     launch_fn=lambda *a: started.append(a),
                     version_fn=lambda port: {"User-Agent": "UA/1", "webSocketDebuggerUrl": "ws://x"})
    return rc, logs, started


def test_login_flow_waits_until_logged_in_then_writes_file(cfg, site, monkeypatch):
    rc, logs, started = run_flow(cfg, site, monkeypatch, ["", ""], [COOKIES[2:], COOKIES])
    assert rc == 0 and started and "not logged in yet" in " ".join(logs)
    assert cfg.cookie_file.read_text().strip() == "uid=SECRET-UID; read=SECRET-READ"
    assert "SECRET" not in " ".join(logs)


def test_login_flow_does_not_write_when_site_rejects_cookies(cfg, site, monkeypatch):
    rc, logs, _ = run_flow(cfg, site, monkeypatch, ["", "q"], [COOKIES, COOKIES], verified=False)
    assert rc == 1 and not cfg.cookie_file.exists()
    assert "does not treat them as logged in" in " ".join(logs)


def test_login_quit_writes_nothing(cfg, site, monkeypatch):
    rc, _, _ = run_flow(cfg, site, monkeypatch, ["q"], [])
    assert rc == 1 and not cfg.cookie_file.exists()


def test_guard_blocks_non_loopback_connections():
    import socket
    with pytest.raises(AssertionError, match="test tried to reach"):
        socket.create_connection(("203.0.113.5", 80), timeout=1)


def test_login_closed_stdin_exits_cleanly(cfg, site, monkeypatch):
    def eof(prompt):
        raise EOFError
    monkeypatch.setattr(login, "debug_version", lambda port, timeout=2.0: None)
    rc = login.login(cfg, port=5555, chrome=(["x"], cfg.data_dir / "p"), ask=eof, log=lambda m: None,
                     launch_fn=lambda *a: None,
                     version_fn=lambda port: {"User-Agent": "UA", "webSocketDebuggerUrl": "ws://x"})
    assert rc == 1 and not cfg.cookie_file.exists()


def test_the_profile_option_replaces_the_default_profile_folder(cfg, tmp_path, monkeypatch):
    from rpol_scrape import cli
    seen = {}
    monkeypatch.setattr(login, "find_chrome", lambda: (["fakechrome"], tmp_path / "default"))
    monkeypatch.setattr(login, "login", lambda c, **kw: seen.update(kw) or 0)
    a = cli._parser().parse_args(["login", "--profile", str(tmp_path / "mine")])
    assert cli.cmd_login(cfg, a) == 0
    assert seen["chrome"] == (["fakechrome"], tmp_path / "mine")
    a = cli._parser().parse_args(["login"])
    cli.cmd_login(cfg, a)
    assert seen["chrome"] is None
