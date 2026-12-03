import pytest

from rpol_scrape.client import Client, LoginExpired, RateLimited
from rpol_scrape.config import Config, ConfigError


def test_fetch_ok_sends_cookies_and_ua(cfg, site, jar):
    c = Client(cfg, jar)
    r = c.fetch(site.url + "/")
    assert r.status == 200 and b"specialaction=logout" in r.body
    assert "uid=U" in site.requests[0][1] and "read=R" in site.requests[0][1]


def test_login_check_aborts_when_marker_missing(cfg, site, jar):
    site.logged_in = False
    with pytest.raises(LoginExpired):
        Client(cfg, jar).fetch(site.url + "/")


def test_allowlist_blocks_logout_and_foreign_hosts(cfg, site, jar):
    c = Client(cfg, jar)
    for url in [site.url + "/login.cgi?specialaction=logout", "https://example.com/", site.url + "/x.cgi",
                site.url + "/private.cgi?gi=1&markread=1", site.url + "/game.php?gi=1&markread=1"]:
        with pytest.raises(ValueError):
            c.fetch(url)
    assert site.requests == []


def test_pacing_waits_between_requests(cfg, site, jar):
    cfg.delay = 2.0
    now, slept = [100.0], []
    c = Client(cfg, jar, sleep=lambda s: (slept.append(s), now.__setitem__(0, now[0] + s)),
               clock=lambda: now[0])
    c.fetch(site.url + "/")
    c.fetch(site.url + "/")
    assert slept == [2.0]


def test_429_backs_off_then_succeeds_or_raises(cfg, site, jar):
    cfg.backoff = (5, 10)
    slept = []
    site.overrides["/"] = (429, b"slow down")
    c = Client(cfg, jar, sleep=slept.append)
    with pytest.raises(RateLimited):
        c.fetch(site.url + "/")
    assert [s for s in slept if s >= 5] == [5, 10] and len(site.requests) == 3


def test_server_error_is_a_recorded_failure_not_an_exception(cfg, site, jar):
    site.overrides["/"] = (503, b"x")
    r = Client(cfg, jar).fetch(site.url + "/")
    assert r.status == 503 and r.body is None


def test_network_error_is_status_zero(cfg, jar):
    cfg.base_url = "http://127.0.0.1:9"
    r = Client(cfg, jar).fetch("http://127.0.0.1:9/")
    assert r.status == 0 and r.error


def test_base_url_must_be_https_rpol_or_loopback():
    Config(game="1", base_url="https://rpol.net")
    Config(game="1", base_url="http://127.0.0.1:8000")
    for bad in ["http://rpol.net", "https://evil.example", "http://192.168.1.5"]:
        with pytest.raises(ConfigError):
            Config(game="1", base_url=bad)
    with pytest.raises(ConfigError):
        Config(game="abc")
