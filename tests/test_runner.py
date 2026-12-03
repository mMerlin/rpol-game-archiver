import json

from rpol_scrape import discover, plan, runner, store
from rpol_scrape.client import Client
from rpol_scrape.plan import make_task


def go(cfg, jar, **kw):
    logs = []
    res = runner.run(cfg, Client(cfg, jar), runner.RunOptions(**kw), log=logs.append)
    return res, logs


def test_first_run_saves_home_and_game_page_with_named_folders(cfg, site, jar):
    res, _ = go(cfg, jar, max_requests=5)
    assert res.saved == 3 and res.reason == "done"
    raw = cfg.raw_root
    assert [p.name for p in (raw / "_account").glob("home-*.html")]
    gdir = raw / "1-test-game"  # name parsed from <title>, prefix stripped
    assert (gdir / "lists/public-p001.html").exists()
    assert json.loads((gdir / "game.json").read_text())["gi"] == "1"
    assert "uid" not in (gdir / "manifest.jsonl").read_text()


def test_resume_never_refetches(cfg, site, jar):
    res, _ = go(cfg, jar, max_requests=1)
    assert res.reason == "max-requests" and res.requests == 1
    go(cfg, jar, max_requests=5)
    go(cfg, jar, max_requests=5)
    assert sorted(site.paths()) == ["/", "/game.php?gi=1", "/private.cgi?gi=1"]


def test_kill_between_save_and_manifest_refetches_once(cfg, site, jar, monkeypatch):
    class Boom(Exception):
        pass

    real = store.Store.append
    calls = {"n": 0}

    def flaky(self, entry):
        calls["n"] += 1
        if calls["n"] == 2:  # second page: file already written, manifest line lost
            raise Boom
        return real(self, entry)

    monkeypatch.setattr(store.Store, "append", flaky)
    try:
        go(cfg, jar, max_requests=5)
    except Boom:
        pass
    monkeypatch.setattr(store.Store, "append", real)
    n_before = len(site.requests)
    res, _ = go(cfg, jar, max_requests=5)
    assert res.saved == 2 and len(site.requests) == n_before + 2  # the lost page and the one after it
    assert site.paths().count("/") == 1  # the finished page was not repeated
    gdir = store.find_game_dir(cfg.raw_root, "1")
    files = sorted(p.name for p in (gdir / "lists").iterdir())
    assert files == ["private-p001.html", "public-p001.html"]  # same content: no duplicate or temp file


def test_login_expired_aborts_and_saves_nothing(cfg, site, jar):
    site.logged_in = False
    res, logs = go(cfg, jar, max_requests=5)
    assert res.exit_code == runner.EXIT_LOGIN and res.saved == 0
    assert not cfg.raw_root.exists() or not list(cfg.raw_root.rglob("*.html"))
    assert any("cookie" in l.lower() for l in logs)


def test_stop_file_halts_and_blocks_start(cfg, site, jar):
    cfg.data_dir.mkdir(parents=True)
    cfg.stop_file.write_text("")
    res, _ = go(cfg, jar)
    assert res.reason == "stop-file" and site.requests == []


def test_stop_file_created_mid_run_stops_cleanly(cfg, site, jar):
    c = Client(cfg, jar)
    orig = c.fetch

    def fetch_then_stop(url):
        r = orig(url)
        cfg.data_dir.mkdir(parents=True, exist_ok=True)
        cfg.stop_file.write_text("")
        return r

    c.fetch = fetch_then_stop
    res = runner.run(cfg, c, runner.RunOptions(max_requests=5), log=lambda m: None)
    assert res.reason == "stop-file" and res.requests == 1


def test_dry_run_makes_no_requests_and_creates_nothing(cfg, site, jar):
    res, logs = go(cfg, jar, dry_run=True)
    assert site.requests == [] and not cfg.raw_root.exists()
    assert res.pending_by_kind == {"account-home": 1, "public-list": 1, "private-list": 1}
    assert any("dry run: 3 pending" in l for l in logs)


def test_kinds_filter(cfg, site, jar):
    go(cfg, jar, kinds=["public-list"])
    assert site.paths() == ["/game.php?gi=1"]


def test_failures_recorded_skipped_then_retried(cfg, site, jar):
    site.overrides["/"] = (500, b"x")
    res, _ = go(cfg, jar, max_requests=5)
    assert res.failed == 1 and res.saved == 2
    n = len(site.requests)
    go(cfg, jar, max_requests=5)  # failed entry is not retried by default
    assert site.paths().count("/") == 1 and len(site.requests) == n
    del site.overrides["/"]
    res, _ = go(cfg, jar, max_requests=5, retry_failed=True)
    assert res.saved == 1 and site.paths().count("/") == 2


def test_three_failures_in_a_row_abort(cfg, site, jar, monkeypatch):
    for p in ("/", "/game.php?gi=1"):
        site.overrides[p] = (500, b"x")
    cfg.max_consecutive_failures = 2
    res, _ = go(cfg, jar, max_requests=5)
    assert res.exit_code == runner.EXIT_FAILURES


def test_refetch_by_kind_and_changed_content_keeps_old_copy(cfg, site, jar):
    go(cfg, jar, max_requests=5)
    site.pages["/game.php?gi=1"] += " more"
    res, _ = go(cfg, jar, max_requests=5, refetch="public-list")
    assert res.saved == 1
    gdir = store.find_game_dir(cfg.raw_root, "1")
    names = sorted(p.name for p in (gdir / "lists").iterdir() if p.name.startswith("public"))
    assert len(names) == 2 and names[0] == "public-p001.html" and "@" in names[1]


def test_reset_supersedes_without_deleting(cfg, site, jar):
    from rpol_scrape import cli
    go(cfg, jar, max_requests=5)
    gdir = store.find_game_dir(cfg.raw_root, "1")
    cli.cmd_reset(cfg, type("A", (), {"kind": "public-list"})(), log=lambda m: None)
    assert (gdir / "lists/public-p001.html").exists()
    res, _ = go(cfg, jar, max_requests=5)
    assert res.saved == 1


def test_discovered_children_are_queued_and_links_to_logout_never_requested(cfg, site, jar, monkeypatch):
    site.pages["/game.php?gi=1"] = (
        '<title>RPoL: Test Game!</title><a href="/login.cgi?specialaction=logout">x</a>')

    def fake(body, url, c):
        return [make_task("public-list", c.base_url + "/game.php?gi=1&threadpage=2", page=2),
                make_task("public-list", c.base_url + "/login.cgi?specialaction=logout", page=3)]

    monkeypatch.setitem(discover.REGISTRY, "public-list", fake)
    site.pages["/game.php?gi=1&threadpage=2"] = site.pages["/game.php?gi=1"]
    res, logs = go(cfg, jar, max_requests=10)
    assert any("outside the allowlist" in l for l in logs) and res.failed == 0
    assert not any("logout" in p for p in site.paths())
    assert "/game.php?gi=1&threadpage=2" in site.paths()


def test_stop_after_kind(cfg, site, jar):
    res, _ = go(cfg, jar, max_requests=5, stop_after="account-home")
    assert res.reason == "stop-after" and site.paths() == ["/"]
