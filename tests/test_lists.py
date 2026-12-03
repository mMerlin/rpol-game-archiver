import json
from pathlib import Path

import pytest

from rpol_scrape import cli, discover, inventory, layout, runner, store
from rpol_scrape.client import Client
from rpol_scrape.tasks import make_task

FIX = Path(__file__).parent / "fixtures"


def fx(name) -> bytes:
    return (FIX / name).read_bytes()


# ---- row parsing ----

def test_public_rows_fields():
    rows = inventory.parse_rows(fx("public_p1.html"), "https://rpol.net/game.php?gi=1", "public")
    assert [r.ti for r in rows] == ["5", "9", "8", "7"]
    notice, open_a, long_closed, empty = rows
    assert notice.notice and notice.closed and notice.title == "Fixture rules & tallies"
    assert (notice.group, notice.starter, notice.replies) == ("0", "Gm", 27)
    assert (notice.last_reply, notice.last_by, notice.date) == ("07:31, Sat 02 Oct 2021", "Gm", "111")
    assert not open_a.closed and not open_a.notice and open_a.has_first_link is False
    assert long_closed.closed and long_closed.replies == 984 and long_closed.has_first_link
    assert empty.replies == 0 and empty.posted.startswith("10:00, Mon 01 Jan 2024") and empty.last_reply == ""
    assert all(r.page == 1 and r.scope == "public" for r in rows)


def test_private_rows_with_unclosed_list_items_do_not_leak_into_each_other():
    rows = inventory.parse_rows(fx("private_p1.html"), "https://rpol.net/private.cgi?gi=1", "private")
    assert [(r.ti, r.ci, r.starter, r.replies) for r in rows] == [
        ("195", "77", "Me", 0), ("190", "77", "Pat", 11), ("180", "77", "Gm", 1)]
    zero, many, one = rows
    assert zero.posted == "01:28, Sat 07 Feb" and zero.last_reply == "" and zero.last_by == "the author"
    assert (many.last_reply, many.last_by, many.to) == ("09:10, Mon 02 Feb", "Me", "[2] Gm & Pat")
    assert many.has_first_link and not zero.has_first_link and not one.has_first_link  # own links only
    assert "Pat" not in zero.details and "Single" not in many.details  # no text from nested rows
    assert inventory.problems(rows, {}) == []


def test_unparsed_row_is_kept_and_reported():
    html = fx("public_p1.html").replace(b"with 7 replies.", b"something new")
    rows = inventory.parse_rows(html, "https://rpol.net/game.php?gi=1", "public")
    odd = [r for r in rows if r.ti == "9"][0]
    assert odd.replies is None and "something new" in odd.details
    assert any("not understood" in p for p in inventory.problems(rows, {}))


# ---- discovery ----

def test_public_list_discovers_next_page_and_filter_without_duplicates():
    tasks = discover.discover("public-list", fx("public_p1.html"), "https://rpol.net/game.php?gi=1", None)
    assert [(t.kind, t.ids) for t in tasks] == [("public-list", {"page": 2}), ("group-filter", {})]
    assert tasks[0].url == "https://rpol.net/game.php?gi=1&date=99&threadpage=2"
    assert tasks[0].key == "/game.php?gi=1&threadpage=2"  # no date in the key
    assert tasks[1].url == "https://rpol.net/game.php?gi=1&filter="  # relative href resolved


def test_last_page_has_no_next_link_and_page_bar_is_read():
    last = discover.discover("public-list", fx("public_p2.html"), "https://rpol.net/game.php?gi=1&threadpage=2", None)
    assert [t for t in last if t.kind == "public-list"] == []  # the "Newer" link is page 1, already a seed
    odd = fx("public_p2.html").replace(b'href="/game.php?gi=1&amp;date=99"', b'href="/game.php?gi=1&amp;date=99&amp;threadpage=1"')
    assert [t for t in discover.discover("public-list", odd, "https://rpol.net/x", None) if t.kind == "public-list"] == []
    assert discover.page_bar(fx("public_p1.html")) == (1, 2)
    assert discover.page_bar(b"<html>no bar</html>") is None


def test_private_list_without_paging_discovers_nothing():
    assert discover.discover("private-list", fx("private_p1.html"), "https://rpol.net/private.cgi?gi=1", None) == []


def test_layout_paths():
    r = layout.relpath
    assert r(make_task("public-list", "https://x/", page=2), "S") == "lists/public-p002.html"
    assert r(make_task("private-list", "https://x/", page=1), "S") == "lists/private-p001.html"
    assert r(make_task("group-filter", "https://x/"), "S") == "pages/group-filter.html"


# ---- end to end against the fake site ----

@pytest.fixture
def lists_site(site):
    site.pages["/game.php?gi=1"] = fx("public_p1.html").decode()
    site.pages["/game.php?gi=1&date=99&threadpage=2"] = fx("public_p2.html").decode()
    site.pages["/game.php?gi=1&filter="] = "<html><a href='/login.cgi?specialaction=logout'>x</a> filter form</html>"
    site.pages["/private.cgi?gi=1"] = fx("private_p1.html").decode()
    return site


def go(cfg, jar, **kw):
    logs = []
    res = runner.run(cfg, Client(cfg, jar), runner.RunOptions(**kw), log=logs.append)
    return res, logs


def test_full_list_capture_order_files_and_resume(cfg, lists_site, jar):
    res, _ = go(cfg, jar, max_requests=20)
    assert res.saved == 5 and res.failed == 0
    gdir = store.find_game_dir(cfg.raw_root, "1")
    files = sorted(str(p.relative_to(gdir)) for p in gdir.rglob("*.html"))
    assert files == ["lists/private-p001.html", "lists/public-p001.html", "lists/public-p002.html",
                     "pages/group-filter.html"]
    n = len(lists_site.requests)
    res, _ = go(cfg, jar, max_requests=20)
    assert res.requests == 0 and len(lists_site.requests) == n  # nothing repeated


def test_inventory_after_full_capture(cfg, lists_site, jar):
    go(cfg, jar, max_requests=20)
    threads, checks = inventory.build(runner.open_stores(cfg))
    assert [(t.scope, t.ti) for t in threads] == [
        ("private", "195"), ("private", "190"), ("private", "180"),
        ("public", "5"), ("public", "9"), ("public", "8"), ("public", "7"), ("public", "3")]
    assert checks["public"] == {"pages": [1, 2], "expected": 2}
    assert inventory.problems(threads, checks) == []


def test_inventory_flags_missing_page_and_duplicates(cfg, lists_site, jar):
    go(cfg, jar, max_requests=2)  # home and page 1 only
    threads, checks = inventory.build(runner.open_stores(cfg))
    assert any("page bar says 2" in p for p in inventory.problems(threads, checks))
    dup = threads + [threads[0]]
    assert any("appears on pages" in p for p in inventory.problems(dup, checks))


def test_private_list_waits_for_the_game_folder(cfg, lists_site, jar):
    res, logs = go(cfg, jar, kinds=["private-list"])
    assert res.requests == 0 and lists_site.requests == []
    assert any("game folder not created yet" in l for l in logs)


def test_cli_inventory_table_and_json(cfg, lists_site, jar, capsys):
    cfg.game = "1"
    go(cfg, jar, max_requests=20)
    a = cli._parser().parse_args(["inventory"])
    assert cli.cmd_inventory(cfg, a) == 0
    out = capsys.readouterr().out
    assert "Fixture rules & tallies" in out and "public: 5 threads, 1 notices, 3 closed" in out
    assert "CHECK" not in out
    a = cli._parser().parse_args(["inventory", "--scope", "private", "--json"])
    cli.cmd_inventory(cfg, a)
    data = json.loads(capsys.readouterr().out)
    assert [d["ti"] for d in data] == ["195", "190", "180"]


def test_cli_inventory_before_any_run(cfg, capsys):
    cfg.game = "1"
    assert cli.cmd_inventory(cfg, cli._parser().parse_args(["inventory"])) == 0
    assert "no list pages saved yet" in capsys.readouterr().out
