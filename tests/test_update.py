import pytest

from rpol_scrape import cli, runner, sources, store, thread, update
from rpol_scrape.client import Client

from test_lists import lists_site  # noqa: F401  (fixture)
from test_thread import _all_url, make_thread, ready, run_all, serve_all_threads  # noqa: F401
from test_sources import form, lines  # noqa: F401
from thread_html import message, page


def do_update(cfg, *args):
    logs = []
    code = cli.cmd_update(cfg, cli._parser().parse_args(["update", "--scope", "public", *args]), log=logs.append)
    return code, logs


def change_list(site, old, new):
    for p in ("/game.php?gi=1",):
        assert old in site.pages[p]
        site.pages[p] = site.pages[p].replace(old, new)


@pytest.fixture
def archive(cfg, ready, jar):
    serve_all_threads(ready, long_truncated=False)
    run_all(cfg)
    return ready


def thread_requests(site, before):
    return [p for p in site.paths()[before:] if p.startswith("/display.cgi")]


def test_update_of_an_unchanged_archive_fetches_only_the_lists(cfg, archive):
    n = len(archive.requests)
    code, logs = do_update(cfg)
    assert code == 0 and "0 new thread(s), 0 behind" in "\n".join(logs), logs
    got = archive.paths()[n:]
    assert len(got) == 3 and not thread_requests(archive, n)  # public pages 1 and 2, private page 1
    n = len(archive.requests)
    assert do_update(cfg, "--no-lists")[0] == 0 and len(archive.requests) == n


def test_update_refetches_only_the_thread_that_grew_and_keeps_the_old_copy(cfg, archive):
    change_list(archive, "with 7 replies", "with 8 replies")
    archive.pages[_all_url(9, 222)] = page(ti=9, messages=make_thread(9, ti=9))
    n = len(archive.requests)
    code, logs = do_update(cfg)
    assert code == 0 and "0 new thread(s), 1 behind" in "\n".join(logs)
    assert thread_requests(archive, n) == [_all_url(9, 222)]
    gdir = store.find_game_dir(cfg.raw_root, "1")
    folder = gdir / "threads/public/9-open-thread-a"
    assert len(thread.parse_page((folder / "all.html").read_bytes()).messages) == 9
    assert [p.name for p in folder.iterdir() if "@" in p.name]  # the previous copy is kept
    n = len(archive.requests)
    do_update(cfg, "--no-lists")
    assert not thread_requests(archive, n)  # now current


def test_update_refetches_every_page_of_a_paged_thread_and_resumes(cfg, ready, jar):
    serve_all_threads(ready)  # thread 8 (984 replies): the whole-thread view is truncated, so it is kept paged
    run_all(cfg)
    gdir = store.find_game_dir(cfg.raw_root, "1")
    assert (gdir / "threads/public/8-long-closed-thread/p002.html").exists()
    change_list(ready, "with 984 replies", "with 985 replies")
    n = len(ready.requests)
    code, logs = do_update(cfg, "--max-requests", "4")  # 3 lists, then one thread page
    assert code == 0 or "max-requests" in "\n".join(logs)
    first = thread_requests(ready, n)
    assert first == ["/display.cgi?gi=1&ti=8&date=333&msgpage=1"]  # page 1 first
    # (the site ignores parameter order; the fake serves exact strings, so serve the order update builds)
    ready.pages["/display.cgi?gi=1&ti=8&date=333&msgpage=2"] = ready.pages["/display.cgi?gi=1&ti=8&msgpage=2&date=333"]
    n2 = len(ready.requests)
    assert do_update(cfg, "--no-lists")[0] == 0
    assert thread_requests(ready, n2) == ["/display.cgi?gi=1&ti=8&date=333&msgpage=2"]  # the rest, page 1 not repeated
    n3 = len(ready.requests)
    do_update(cfg, "--no-lists")
    assert len(ready.requests) == n3  # nothing is behind any more


def test_update_dry_run_makes_no_requests(cfg, archive):
    change_list(archive, "with 7 replies", "with 8 replies")
    n = len(archive.requests)
    logs = []
    cli.cmd_update(cfg, cli._parser().parse_args(["update", "--scope", "public", "--dry-run"]), log=logs.append)
    assert len(archive.requests) == n  # the saved lists still say 7: nothing behind yet
    assert "0 behind" in logs[0]


def test_a_page_found_again_is_not_fetched_again(cfg, lists_site, jar):
    from test_lists import go
    go(cfg, jar, max_requests=20)
    n = len(lists_site.requests)
    res, _ = go(cfg, jar, max_requests=20, refetch=lists_site.url + "/game.php?gi=1")
    assert res.requests == 1 and len(lists_site.requests) == n + 1  # page 2 was found again but is saved


def test_sources_noted_as_closed_are_requested_when_the_thread_is_open_now(cfg, archive):
    from test_sources import serve_sources, run_sources
    serve_sources(archive)
    gdir = store.find_game_dir(cfg.raw_root, "1")
    folder = next((gdir / "threads/public").glob("9-*"))
    sources.append_line(folder / sources.FILE, {"msg": 3, "via": "none", "status": "none",
                                                "reason": "another author's post in a closed thread"})
    code, logs = run_sources(cfg, "--max-requests", "20")
    assert lines(cfg)[3]["status"] == "ok" and lines(cfg)[3]["via"] == "quote"


def test_report_lists_coverage_and_gaps_without_requests(cfg, archive, capsys):
    n = len(archive.requests)
    logs = []
    assert cli.cmd_report(cfg, cli._parser().parse_args(["report"]), log=logs.append) == 0
    text = "\n".join(logs)
    assert len(archive.requests) == n
    assert "public: 5 of 5 threads saved (0 behind the list, 0 not saved)" in text
    assert "no saved cast page" in text and "gaps:" in text
    change_list(archive, "with 7 replies", "with 8 replies")
    do_update(cfg, "--max-requests", "3")  # lists only
    logs = []
    cli.cmd_report(cfg, cli._parser().parse_args(["report"]), log=logs.append)
    assert any("thread 9" in l and "behind the list" in l for l in logs)
