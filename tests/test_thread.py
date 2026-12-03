import json

import pytest

from rpol_scrape import cli, discover, layout, plan, runner, store, thread
from rpol_scrape.client import Client
from rpol_scrape.tasks import make_task

from test_lists import fx, lists_site  # noqa: F401  (fixtures)
from thread_html import message, page, thread as make_thread


def test_parse_whole_thread_page_fields():
    msgs = [message(1, author="Gm", ci=5, role="GM", posts=10267, body="Hi <b>there</b>"),
            message(2, author="Pat", ci=12, posts=1234, edited=True, own=True, subject="Re: Topic")]
    tp = thread.parse_page(page(messages=msgs).encode())
    assert (tp.title, tp.starter, tp.group, tp.mode, tp.page, tp.closed) == ("Topic", "Gm", "P", "all", None, False)
    a, b = tp.messages
    assert (a.msg, a.author, a.ci, a.role, a.posts) == (1, "Gm", "5", "GM", 10267)
    assert a.bio == ["Tagline one", "Tagline two"] and a.posted == "Wed 24 Jun 2026 at 01:20"
    assert "<b>there</b>" in a.body_html and a.subject == "Re: Topic" and a.edited == ""
    assert b.posts == 1234 and b.edited.startswith("This message was last edited")
    assert set(a.links) == {"PM", "Info", "quote"} and "edit" in b.links


def test_parse_paged_page_bar_and_closed_marker():
    tp = thread.parse_page(page(messages=make_thread(2), mode="paged", cur=2, total=3).encode())
    assert tp.mode == "paged" and tp.page == (2, 3)
    html = page(messages=make_thread(1)).replace("<span>For group P</span>", "<span>For group P</span><span>Thread closed</span>")
    assert thread.parse_page(html.encode()).closed is True


def test_message_without_number_is_skipped_and_empty_page_is_fine():
    assert thread.parse_page(b"<html><body>nothing</body></html>").messages == []
    html = page(messages=make_thread(1)).replace("msg #1", "no number").replace("id='msg1'", "id='x'")
    assert thread.parse_page(html.encode()).messages == []


# ---- discovery ----

def test_paged_page_discovers_other_pages_only():
    html = page(messages=make_thread(25), mode="paged", cur=1, total=3,
                other_links="<li><a href='/display.cgi?gi=1&amp;ti=99&amp;msgpage=2&amp;date=1'>x</a></li>")
    tasks = discover.discover("thread-page", html.encode(), "https://rpol.net/display.cgi?gi=1&ti=9&msgpage=1&date=222", None)
    assert [(t.ids["page"], t.ids["scope"], t.ids["mode"]) for t in tasks] == [(2, "public", "paged"), (3, "public", "paged")]
    assert tasks[0].url == "https://rpol.net/display.cgi?gi=1&ti=9&msgpage=2&date=222"
    assert tasks[0].key == "/display.cgi?gi=1&msgpage=2&ti=9"


def test_whole_thread_page_discovers_nothing():
    html = page(messages=make_thread(3), mode="paged", cur=1, total=3)  # has msgpage links
    url = "https://rpol.net/display.cgi?gi=1&ti=9&date=222&msgpage=&show=all"
    assert discover.discover("thread-page", html.encode(), url, None) == []


def test_private_thread_links_keep_scope():
    html = page(messages=make_thread(2), mode="paged", cur=1, total=2, priv=True)
    tasks = discover.discover("thread-page", html.encode(),
                              "https://rpol.net/display.cgi?gi=1&priv=1&ti=9&ci=77&msgpage=1&date=222", None)
    assert [(t.ids["scope"], t.ids["page"]) for t in tasks] == [("private", 2)]


# ---- urls, layout ----

class T:  # minimal inventory row
    def __init__(self, scope, ti, date="222", ci="", title="Topic"):
        self.scope, self.ti, self.date, self.ci, self.title = scope, ti, date, ci, title


def test_thread_urls_for_public_and_private(cfg):
    assert plan.thread_url(cfg, T("public", "9"), None).endswith("/display.cgi?gi=1&ti=9&date=222&msgpage=&show=all")
    assert plan.thread_url(cfg, T("private", "9", ci="77"), 1).endswith(
        "/display.cgi?gi=1&priv=1&ti=9&ci=77&date=222&msgpage=1")


def test_thread_tasks_reports_missing_ids(cfg):
    tasks, missing = plan.thread_tasks(cfg, [T("public", "9")], ["9", "10"], "public", "all")
    assert [t.ids["ti"] for t in tasks] == ["9"] and missing == ["10"]
    assert plan.thread_tasks(cfg, [T("public", "9")], ["9"], "private", "all")[1] == ["9"]  # scope matters


def test_thread_folder_slug_chosen_once(tmp_path):
    t1 = make_task("thread-page", "https://x/a", ti="9", scope="public", mode="all", title="First Title!")
    assert layout.relpath(t1, "S", tmp_path) == "threads/public/9-first-title/all.html"
    (tmp_path / "threads/public/9-first-title").mkdir(parents=True)
    t2 = make_task("thread-page", "https://x/b", ti="9", scope="public", page=2, mode="paged", title="Renamed")
    assert layout.relpath(t2, "S", tmp_path) == "threads/public/9-first-title/p002.html"
    t3 = make_task("thread-page", "https://x/c", ti="90", scope="public", mode="all", title="")
    assert layout.relpath(t3, "S", tmp_path) == "threads/public/90/all.html"  # no slug; 9 does not match 90
    t4 = make_task("thread-page", "https://x/d", ti="9", scope="private", mode="all", title="First Title")
    assert layout.relpath(t4, "S", tmp_path).startswith("threads/private/")


# ---- end to end against the fake site ----

def go(cfg, jar, **kw):
    logs = []
    res = runner.run(cfg, Client(cfg, jar), runner.RunOptions(**kw), log=logs.append)
    return res, logs


def run_thread(cfg, jar, ti, mode, scope="public", **kw):
    a = cli._parser().parse_args(["run", "--thread", ti, "--mode", mode, "--scope", scope, "--max-requests", "20"])
    logs = []
    code = cli.cmd_run(cfg, a, log=logs.append)
    return code, logs


@pytest.fixture
def ready(cfg, lists_site, jar):
    """Lists captured (thread 9 has 7 replies, thread 5 has 27) and a cookie file for the CLI."""
    cfg.game = "1"
    cfg.cookie_file.write_text("uid=U; read=R")
    go(cfg, jar, max_requests=20)
    return lists_site


def test_whole_thread_fetch_saves_one_file_and_checks_out(cfg, ready, jar, capsys):
    ready.pages["/display.cgi?gi=1&ti=9&date=222&msgpage=&show=all"] = page(messages=make_thread(8))
    code, _ = run_thread(cfg, jar, "9", "all")
    assert code == 0
    gdir = store.find_game_dir(cfg.raw_root, "1")
    assert (gdir / "threads/public/9-open-thread-a/all.html").exists()
    cli.cmd_check(cfg, cli._parser().parse_args(["check", "--thread", "9"]))
    out = capsys.readouterr().out
    assert "ok: all: 8 messages (#1..#8)" in out and "1 request(s)" in out and "CHECK" not in out


def test_paged_fetch_follows_pages_and_resumes(cfg, ready, jar, capsys):
    q = "gi=1&ti=5&date=111"
    ready.pages[f"/display.cgi?{q}&msgpage=1"] = page(ti=5, messages=make_thread(3, ti=5), mode="paged", cur=1, total=2, date=111)
    ready.pages["/display.cgi?gi=1&ti=5&msgpage=2&date=111"] = page(
        ti=5, messages=[message(i, ti=5) for i in range(4, 29)], mode="paged", cur=2, total=2, date=111)
    code, _ = run_thread(cfg, jar, "5", "paged")
    assert code == 0
    gdir = store.find_game_dir(cfg.raw_root, "1")
    names = sorted(p.name for p in (gdir / "threads/public/5-fixture-rules-tallies").iterdir())
    assert names == ["p001.html", "p002.html"]
    n = len(ready.requests)
    run_thread(cfg, jar, "5", "paged")
    assert len(ready.requests) == n  # nothing repeated
    cli.cmd_check(cfg, cli._parser().parse_args(["check", "--thread", "5"]))
    out = capsys.readouterr().out
    assert "ok: paged: 28 messages (#1..#28) on 2 page(s); 2 request(s)" in out and "CHECK" not in out
    gdir = store.find_game_dir(cfg.raw_root, "1")
    assert all("elapsed" in e for e in store.Store(gdir).entries() if e["kind"] == "thread-page")


def test_check_reports_gap_count_mismatch_and_missing_page(cfg, ready, jar, capsys):
    msgs = [m for m in make_thread(8) if "msg #3<" not in m]  # drop message 3
    ready.pages["/display.cgi?gi=1&ti=9&date=222&msgpage=&show=all"] = page(messages=msgs)
    run_thread(cfg, jar, "9", "all")
    cli.cmd_check(cfg, cli._parser().parse_args(["check", "--thread", "9"]))
    out = capsys.readouterr().out
    assert "1 number(s) missing: [3]" in out and "7 messages, the list says 8" in out and "CHECK" not in out
    # paged: only page 1 of 2 saved
    ready.pages["/display.cgi?gi=1&ti=5&date=111&msgpage=1"] = page(
        ti=5, messages=make_thread(25, ti=5), mode="paged", cur=1, total=2, date=111)
    ready.overrides["/display.cgi?gi=1&ti=5&msgpage=2&date=111"] = (500, b"x")
    run_thread(cfg, jar, "5", "paged")
    cli.cmd_check(cfg, cli._parser().parse_args(["check", "--thread", "5"]))
    assert "pages saved [1], the page bar says 2" in capsys.readouterr().out


def test_both_modes_are_compared(cfg, ready, jar, capsys):
    same = make_thread(8)
    ready.pages["/display.cgi?gi=1&ti=9&date=222&msgpage=&show=all"] = page(messages=same)
    ready.pages["/display.cgi?gi=1&ti=9&date=222&msgpage=1"] = page(messages=same, mode="paged", cur=1, total=1)
    run_thread(cfg, jar, "9", "all")
    run_thread(cfg, jar, "9", "paged")
    cli.cmd_check(cfg, cli._parser().parse_args(["check", "--thread", "9"]))
    assert "modes agree" in capsys.readouterr().out
    # change one body in the paged copy
    ready.pages["/display.cgi?gi=1&ti=9&date=222&msgpage=1"] = page(
        messages=[m.replace("Hello.", "Changed.") if "msg #4<" in m else m for m in same], mode="paged", cur=1, total=1)
    run_thread(cfg, jar, "9", "paged")  # already saved: refetch needed
    cli.cmd_run(cfg, cli._parser().parse_args(["run", "--thread", "9", "--mode", "paged", "--refetch", "thread-page"]), log=lambda m: None)
    cli.cmd_check(cfg, cli._parser().parse_args(["check", "--thread", "9"]))
    assert "modes differ" in capsys.readouterr().out


def test_unknown_thread_id_is_refused_without_requests(cfg, ready, jar):
    n = len(ready.requests)
    code, logs = run_thread(cfg, jar, "999", "all")
    assert code == 2 and len(ready.requests) == n and any("not in the public inventory" in l for l in logs)


def test_private_thread_fetch_uses_priv_ci_and_scope_folder(cfg, ready, jar):
    ready.pages["/display.cgi?gi=1&priv=1&ti=190&ci=77&date=9190&msgpage=&show=all"] = page(
        ti=190, messages=make_thread(12, ti=190), priv=True)
    code, logs = run_thread(cfg, jar, "190", "all", scope="private")
    gdir = store.find_game_dir(cfg.raw_root, "1")
    assert code == 0 and (gdir / "threads/private/190-group-plan/all.html").exists()


def test_check_paged_page1_may_be_short_but_later_pages_must_be_full():
    def tp(nums, cur, total):
        return thread.parse_page(page(messages=[message(i) for i in nums], mode="paged", cur=cur, total=total).encode())
    ok = {("paged", 1): ({}, tp(range(1, 16), 1, 2)), ("paged", 2): ({}, tp(range(16, 41), 2, 2))}
    assert not [l for l in thread.check_thread(ok, 40) if l.startswith("CHECK")]
    bad = {("paged", 1): ({}, tp(range(1, 26), 1, 2)), ("paged", 2): ({}, tp(range(26, 41), 2, 2))}
    assert any("page 2 has 15 messages" in l for l in thread.check_thread(bad, 40))


def test_check_count_shortfall_explained_by_gap():
    msgs = {("all", None): ({}, thread.parse_page(page(
        messages=[m for m in make_thread(8) if "msg #3<" not in m]).encode()))}
    out = thread.check_thread(msgs, 8)
    assert any("explained by the missing number(s) [3]" in l for l in out)
    assert not [l for l in out if l.startswith("CHECK") and "list says" in l]


def test_check_more_messages_than_list_count_is_a_note_not_a_problem():
    pages = {("all", None): ({}, thread.parse_page(page(messages=make_thread(10)).encode()))}
    out = thread.check_thread(pages, 8)
    assert any(l.startswith("note:") and "2 more than counted" in l for l in out)
    assert not [l for l in out if l.startswith("CHECK")]


# ---- M3: every public thread, with the paging fallback ----

def _all_url(ti, date):
    return f"/display.cgi?gi=1&ti={ti}&date={date}&msgpage=&show=all"


def serve_all_threads(site, long_truncated=True):
    site.pages[_all_url(5, 111)] = page(ti=5, messages=make_thread(28, ti=5))
    site.pages[_all_url(9, 222)] = page(ti=9, messages=make_thread(8, ti=9))
    site.pages[_all_url(7, 444)] = page(ti=7, messages=make_thread(1, ti=7))
    site.pages[_all_url(3, 555)] = page(ti=3, messages=make_thread(13, ti=3))
    # thread 8 (984 replies): the whole-thread view stops early, as RPoL documents for long threads
    n = 500 if long_truncated else 985
    site.pages[_all_url(8, 333)] = page(ti=8, messages=make_thread(n, ti=8))
    site.pages["/display.cgi?gi=1&ti=8&date=333&msgpage=1"] = page(
        ti=8, messages=make_thread(10, ti=8), mode="paged", cur=1, total=2, date=333)
    site.pages["/display.cgi?gi=1&ti=8&msgpage=2&date=333"] = page(
        ti=8, messages=[message(i, ti=8) for i in range(11, 986)], mode="paged", cur=2, total=2, date=333)


def run_all(cfg, *extra, max_requests="50"):
    a = cli._parser().parse_args(["run", "--all-threads", "--max-requests", max_requests, *extra])
    logs = []
    code = cli.cmd_run(cfg, a, log=logs.append)
    return code, logs


def test_all_threads_fetches_each_once_and_falls_back_to_paged(cfg, ready, jar, capsys):
    serve_all_threads(ready)
    before = len(ready.requests)
    code, logs = run_all(cfg)
    assert code == 0
    fetched = [p for p in ready.paths()[before:]]
    assert len(fetched) == 7  # 5 whole-thread requests + 2 pages for the thread that fell back
    assert any("thread 8: show=all unusable" in l and "truncated" in l for l in logs)
    gdir = store.find_game_dir(cfg.raw_root, "1")
    t8 = gdir / "threads/public/8-long-closed-thread"
    assert sorted(p.name for p in t8.iterdir()) == ["all-unusable.html", "p001.html", "p002.html"]
    assert (gdir / "threads/public/9-open-thread-a/all.html").exists()
    # nothing repeats on a second run, and the fallback is remembered
    n = len(ready.requests)
    code, logs = run_all(cfg)
    assert len(ready.requests) == n and "0 requests" in logs[-1]
    cli.cmd_check(cfg, cli._parser().parse_args(["check", "--thread", "8"]))
    out = capsys.readouterr().out
    assert "show=all set aside" in out and "ok: paged: 985 messages (#1..#985) on 2 page(s)" in out
    # (the shortened fixture pages of this test are not 25 long, so a paging CHECK is expected)


def test_all_threads_resumes_after_a_limit_and_status_reports(cfg, ready, jar, capsys):
    serve_all_threads(ready, long_truncated=False)
    code, logs = run_all(cfg, max_requests="2")
    assert "max-requests" in logs[-1]
    cli.cmd_status(cfg)
    assert "threads saved: public 2 of 5, private 0 of 3" in capsys.readouterr().out
    code, logs = run_all(cfg)
    assert code == 0
    cli.cmd_status(cfg)
    out = capsys.readouterr().out
    assert "threads saved: public 5 of 5, private 0 of 3" in out and "0 consistency item(s)" in out


def test_status_lists_consistency_failures(cfg, ready, jar, capsys):
    serve_all_threads(ready, long_truncated=False)
    ready.pages[_all_url(9, 222)] = page(ti=9, messages=[m for m in make_thread(8, ti=9) if "msg #8<" not in m])
    run_all(cfg)
    cli.cmd_status(cfg)
    out = capsys.readouterr().out
    assert "1 consistency item(s)" in out and "public thread 9" in out


def test_failed_whole_thread_request_on_a_long_thread_falls_back(cfg, ready, jar):
    serve_all_threads(ready)
    ready.overrides[_all_url(8, 333)] = (500, b"error")
    code, logs = run_all(cfg)
    assert any("thread 8: show=all unusable (http 500)" in l for l in logs)
    gdir = store.find_game_dir(cfg.raw_root, "1")
    assert (gdir / "threads/public/8-long-closed-thread/p002.html").exists()
    n = len(ready.requests)
    run_all(cfg)  # the failed request is not repeated: the paged copy stands
    assert len(ready.requests) == n


def test_all_threads_needs_lists_and_both_scopes_need_all_threads(cfg, jar, site):
    cfg.game = "1"
    cfg.cookie_file.write_text("uid=U; read=R")
    code, logs = run_all(cfg)
    assert code == runner.EXIT_CONFIG and "run `rpol-scrape run` first" in logs[0]
    a = cli._parser().parse_args(["run", "--thread", "9", "--scope", "both"])
    assert cli.cmd_run(cfg, a, log=logs.append) == runner.EXIT_CONFIG and "goes with --all-threads" in logs[-1]


def test_unusable_reason_signs():
    ok = thread.parse_page(page(messages=make_thread(8)).encode())
    assert thread.unusable_reason(ok, 8) is None
    assert thread.unusable_reason(ok, 9) is None  # one short could be a deleted last post
    assert "truncated" in thread.unusable_reason(ok, 50)
    assert "no messages" in thread.unusable_reason(thread.parse_page(page(messages=[]).encode()), 5)
    paged = thread.parse_page(page(messages=make_thread(3), mode="paged", cur=1, total=2).encode())
    assert "whole-thread marker" in thread.unusable_reason(paged, 3)


def test_paged_pages_are_fetched_in_page_order(cfg, ready, jar):
    q = "gi=1&ti=5&date=111"
    bar = lambda cur: page(ti=5, messages=make_thread(3, ti=5), mode="paged", cur=cur, total=6, date=111, reverse=True)
    for n in range(1, 7):
        ready.pages[f"/display.cgi?{q}&msgpage={n}" if n == 1 else f"/display.cgi?gi=1&ti=5&msgpage={n}&date=111"] = bar(n)
    code, _ = run_thread(cfg, jar, "5", "paged")
    pages = [p.split("msgpage=")[1].split("&")[0] for p in ready.paths() if "ti=5" in p]
    assert pages == ["1", "2", "3", "4", "5", "6"]


def test_site_disabled_notice_is_recognised():
    html = page(messages=[]).replace("<section", "<p>Disabled. This thread is over the post limit of 1,000 messages.&nbsp; "
                                     "Viewing all messages has been disabled.</p><section", 1)
    tp = thread.parse_page(html.encode())
    assert tp.all_disabled and "disabled the whole-thread view" in thread.unusable_reason(tp, 1021)
    assert not thread.parse_page(page(messages=make_thread(2)).encode()).all_disabled


def test_identical_duplicate_message_is_a_note_and_counted_once():
    msgs = make_thread(5)
    pages = {("all", None): ({}, thread.parse_page(page(messages=msgs[:4] + [msgs[3]] + msgs[4:]).encode()))}
    out = thread.check_thread(pages, 5)
    assert any(l.startswith("note:") and "[4]" in l and "identical" in l for l in out)
    assert any("ok: all: 5 messages" in l for l in out) and not [l for l in out if l.startswith("CHECK")]


def test_duplicate_with_different_content_is_a_check():
    a, b = message(4), message(4, body="Different.")
    pages = {("all", None): ({}, thread.parse_page(page(messages=[message(1), message(2), message(3), a, b, message(5)]).encode()))}
    assert any(l.startswith("CHECK") and "different content" in l for l in thread.check_thread(pages, 6))


def test_two_messages_labelled_with_the_same_number_and_a_missing_next_are_both_kept():
    ms = [message(1), message(2), message(3), message(4), message(4, body="Second."), message(6)]
    pages = {("all", None): ({}, thread.parse_page(page(messages=ms).encode()))}
    out = thread.check_thread(pages, 6)
    assert any(l.startswith("note:") and "labelled on two different messages" in l for l in out)
    assert not [l for l in out if l.startswith("CHECK")]
    assert any("ok: all: 6 messages" in l for l in out)


# ---- M4: private threads ----

def _priv_url(ti, date, suffix="&msgpage=&show=all"):
    return f"/display.cgi?gi=1&priv=1&ti={ti}&ci=77&date={date}{suffix}"


def serve_private(site):
    site.pages[_priv_url(195, 9195)] = page(ti=195, priv=True, messages=make_thread(1, ti=195, priv=True))
    site.pages[_priv_url(190, 9190)] = page(ti=190, priv=True, messages=make_thread(12, ti=190, priv=True))
    site.pages[_priv_url(180, 9180)] = page(ti=180, priv=True, messages=make_thread(2, ti=180, priv=True))


def test_all_private_threads_use_priv_and_ci_and_never_touch_forbidden_urls(cfg, ready, jar, capsys):
    serve_private(ready)
    before = len(ready.requests)
    code, logs = run_all(cfg, "--scope", "private")
    assert code == 0 and len(ready.requests) - before == 3
    assert all("priv=1" in p and "ci=77" in p for p in ready.paths()[before:])
    gdir = store.find_game_dir(cfg.raw_root, "1")
    assert sorted(p.name for p in (gdir / "threads/private").iterdir()) == [
        "180-single-reply", "190-group-plan", "195-pitch-to-the-gm"]
    cli.cmd_status(cfg)
    out = capsys.readouterr().out
    assert "private 3 of 3" in out and "public 0 of 5" in out and "0 consistency item(s)" in out
    assert "forbidden URLs (delete, download, logout, markread) in the manifests: 0" in out
    cli.cmd_check(cfg, cli._parser().parse_args(["check", "--scope", "private"]))  # whole game, no crash
    assert not any(any(w in p for w in ("delete", "download", "markread", "logout")) for p in ready.paths()[before:])


def test_both_scopes_in_one_run_and_private_fallback(cfg, ready, jar):
    serve_all_threads(ready)
    serve_private(ready)
    ready.pages[_priv_url(190, 9190)] = page(ti=190, priv=True, messages=[])  # unusable: no messages
    ready.pages[_priv_url(190, 9190, "&msgpage=1")] = page(
        ti=190, priv=True, messages=make_thread(12, ti=190, priv=True), mode="paged", cur=1, total=1, date=9)
    code, logs = run_all(cfg, "--scope", "both")
    assert code == 0 and any("thread 190: show=all unusable" in l for l in logs)
    gdir = store.find_game_dir(cfg.raw_root, "1")
    assert (gdir / "threads/private/190-group-plan/p001.html").exists()
    assert (gdir / "threads/public/9-open-thread-a/all.html").exists()


def test_delete_and_download_links_are_forbidden():
    from rpol_scrape import safety
    for u in ["https://rpol.net/private.cgi?gi=1&delete=5", "https://rpol.net/display.cgi?gi=1&ti=2&action=delete",
              "https://rpol.net/display.cgi?gi=1&ti=2&download=1", "https://rpol.net/private.cgi?gi=1&markread=1",
              "https://rpol.net/download.cgi?gi=1"]:
        assert safety.forbidden(u) and not safety.is_allowed(u)
    assert not safety.forbidden("https://rpol.net/display.cgi?gi=1&priv=1&ti=2&ci=7&date=3&msgpage=2")


# ---- M5: supporting pages ----

def cast_row(ci, name, linked=True, role="player"):
    who = (f'<a href="/gameinfo.php?action=viewdescription&gi=1&ci={ci}" title="View the character description for {name}">{name}</a>'
           if linked else name)
    return (f"<div class='hovershow'><div class='info_box'><div class='table w-100'><div class='tr vat'>"
            f"<div class='td p0 w-45'>{who}<div class='hidden med'>Posts: 5</div></div><div class='td'>5</div>"
            f"<div class='td'>{role}</div><div class='td'>07 Aug '18</div></div></div>"
            f"<div class='hidden med'>View: <a href=\"/gameinfo.php?gi=1&amp;action=viewdescription&amp;ci={ci}\">Description</a>"
            f"</div></div></div>")


def serve_support(site):
    out = '<html><a href="/login.cgi?specialaction=logout">x</a>%s</html>'
    site.pages["/gameinfo.php?gi=1"] = out % ('<img src="/img/map.png"><a href="/gameinfo.php?action=viewmap&amp;gi=1">Game Map</a>'
                                               '<a href="/gameinfo.php?action=cast&amp;gi=1">Cast</a>')
    site.pages["/gameinfo.php?action=cast&gi=1"] = out % (
        cast_row(12, "Pat Q") + cast_row(13, "Gm Person") + cast_row(16, "Miss Plain", linked=False, role="NPC"))
    site.pages["/usermodules/profile.cgi?gi=1"] = out % (
        '<a href="/usermodules/profile.cgi?action=rolls&amp;gi=1&amp;ci=12&amp;timestamp=555">rolls</a>')
    site.pages["/usermodules/diceroller.cgi?gi=1"] = out % "dice log"
    site.pages["/usermodules/profile.cgi?action=spad&gi=1"] = out % "notes"
    site.pages["/gameinfo.php?action=viewmap&gi=1"] = out % (
        '<img src="./games/1/misc/gamemap.png?77"><form action="gameinfo.php" method="post">'
        "<select name='gamemap'><option value='main'>--- select another map ---</option>"
        "<option value='0'>Map/Image for group 0 </option></select></form>")
    site.pages["/gameinfo.php?action=viewmap&gi=1&gamemap=0"] = out % '<img src="/games/1/misc/g0.png">'
    for ci in (12, 13, 16):
        site.pages[f"/gameinfo.php?action=viewdescription&gi=1&ci={ci}"] = out % f"desc {ci}"
        site.pages[f"/gameinfo.php?gi=1&ci={ci}"] = out % f"info {ci}"
    site.pages["/usermodules/profile.cgi?action=rolls&gi=1&ci=12&timestamp=555"] = out % "rolls"


def run_support(cfg, *extra, max_requests="60"):
    a = cli._parser().parse_args(["run", "--supporting", "--max-requests", max_requests, *extra])
    logs = []
    code = cli.cmd_run(cfg, a, log=logs.append)
    return code, logs


def test_supporting_pages_are_opt_in(cfg, ready, jar):
    serve_support(ready)
    code, logs = run_support(cfg, "--kinds", "game-info", "--dry-run")
    assert "1 pending" in logs[0]
    n = len(ready.requests)
    a = cli._parser().parse_args(["run", "--max-requests", "20"])
    cli.cmd_run(cfg, a, log=lambda m: None)  # no --supporting: nothing new is requested
    assert not any("gameinfo" in p or "usermodules" in p for p in ready.paths()[n:])


def test_supporting_pages_are_found_and_saved_with_readable_names(cfg, ready, jar, capsys):
    serve_support(ready)
    code, logs = run_support(cfg)
    assert code == 0, logs
    gdir = store.find_game_dir(cfg.raw_root, "1")
    names = sorted(p.name for p in (gdir / "pages").iterdir())
    assert names == ["cast.html", "character-desc-12-pat-q.html", "character-desc-13-gm-person.html",
                     "character-desc-16-miss-plain.html", "character-info-12-pat-q.html",
                     "character-info-13-gm-person.html", "character-info-16-miss-plain.html", "dice-roller.html",
                     "game-info.html", "group-filter.html", "map-0-map-image-for-group-0.html", "map-main-main.html",
                     "my-character.html", "rolls-12-555.html", "scratchpad.html"]
    n = len(ready.requests)
    run_support(cfg)
    assert len(ready.requests) == n  # resume: nothing repeated
    cli.cmd_images(cfg, log=print)
    out = capsys.readouterr().out
    assert "image address(es)" in out


def test_character_links_in_thread_posts_do_not_add_fetches(cfg, ready, jar):
    serve_support(ready)
    body = page(ti=9, messages=make_thread(2, ti=9)).replace(
        "<section", '<a href="/gameinfo.php?action=viewdescription&amp;gi=1&amp;ci=14">Poster</a>'
        '<a href="/gameinfo.php?gi=1&amp;ci=15">Info</a><section', 1)
    ready.pages["/display.cgi?gi=1&ti=9&date=222&msgpage=&show=all"] = body
    run_thread(cfg, jar, "9", "all")
    run_support(cfg)
    names = {p.name for p in (store.find_game_dir(cfg.raw_root, "1") / "pages").iterdir()}
    assert not any("-14" in n or "-15" in n for n in names)  # only the cast decides


def test_support_pages_never_follow_forbidden_links(cfg, ready, jar):
    serve_support(ready)
    ready.pages["/gameinfo.php?gi=1"] += ('<a href="/gameinfo.php?action=viewmap&gi=1&gamemap=9&delete=1">x</a>'
                                           '<a href="/login.cgi?specialaction=logout">out</a>')
    run_support(cfg)
    assert not any("delete" in p or "logout" in p or "gamemap=9" in p for p in ready.paths())


def test_cast_rows_give_names_even_without_a_name_link_and_generic_words_are_ignored():
    body = (cast_row(7, "Casey") + cast_row(9, "Miss Plain", linked=False, role="NPC")).encode()
    class C:  # noqa
        game, base_url = "1", "https://rpol.net"
    ts = discover.discover("cast", body, "https://rpol.net/", C())
    got = {(t.kind, t.ids["ci"]): t.ids["title"] for t in ts}
    assert got == {("character-desc", "7"): "Casey", ("character-info", "7"): "Casey",
                   ("character-desc", "9"): "Miss Plain", ("character-info", "9"): "Miss Plain"}
    rows = discover.cast_rows(body)
    assert [(r["ci"], r["name"], r["role"]) for r in rows] == [("7", "Casey", "player"), ("9", "Miss Plain", "NPC")]


def test_relabel_renames_poorly_named_character_files_and_updates_the_manifest(cfg, ready, jar, capsys):
    serve_support(ready)
    run_support(cfg)
    gdir = store.find_game_dir(cfg.raw_root, "1")
    good = gdir / "pages/character-desc-12-pat-q.html"
    bad = gdir / "pages/character-desc-12-description.html"
    st = store.Store(gdir)
    e = next(e for e in st.latest().values() if e["kind"] == "character-desc" and e["ids"]["ci"] == "12")
    good.rename(bad)  # simulate an early run that labelled the file with a link word
    st.append({**e, "file": "pages/character-desc-12-description.html"})
    cli.cmd_relabel(cfg, cli._parser().parse_args(["relabel"]))
    assert "to rename (run again with --apply)" in capsys.readouterr().out and bad.exists()
    cli.cmd_relabel(cfg, cli._parser().parse_args(["relabel", "--apply"]))
    assert good.exists() and not bad.exists()
    e = next(e for e in store.Store(gdir).latest().values() if e["kind"] == "character-desc" and e["ids"]["ci"] == "12")
    assert e["file"] == "pages/character-desc-12-pat-q.html"


# ---- characters: the cast is authoritative; deleted characters keep their names from posts ----

def deleted_post(n, name, ci):
    return (f"<div class='message'><a id='{n}'></a><div class='messagedetails'><span class='messageauthor'>{name}</span> "
            f"<a class='characterportrait' href=\"/gameinfo.php?action=viewdescription&amp;gi=1&amp;ci={ci}\">"
            f"<img src='x.jpg'></a><div class='authoringdetails'><div class='characterdetails'>player, 5 posts</div>"
            f"Sun 15 Jan 2017<br>at 22:01</div></div><div class='messagecontent'><div class='messagetitle'>"
            f"<ul class='messageheader'><li>msg #{n}</li></ul><h2>Re: T</h2></div>"
            f"<div class='messagebody' id='msg{n}'>Hi.</div></div></div>")


def test_deleted_character_name_and_id_come_from_the_portrait_link():
    tp = thread.parse_page(page(messages=[deleted_post(1, "Robin", 91234)]).encode())
    assert (tp.messages[0].author, tp.messages[0].ci) == ("Robin", "91234")


def test_characters_command_marks_deleted_ones_and_cast_decides_what_is_fetched(cfg, ready, jar, capsys):
    serve_support(ready)
    ready.pages["/display.cgi?gi=1&ti=9&date=222&msgpage=&show=all"] = page(
        ti=9, messages=[deleted_post(1, "Robin", 99)] + [deleted_post(n, "Pat Q", 12) for n in range(2, 9)])
    run_thread(cfg, jar, "9", "all")
    code, logs = run_support(cfg)
    gdir = store.find_game_dir(cfg.raw_root, "1")
    names = {p.name for p in (gdir / "pages").iterdir()}
    assert not any("-99" in n for n in names)  # a character only seen in posts is not fetched
    assert {"character-desc-12-pat-q.html", "character-info-12-pat-q.html",
            "character-desc-13-gm-person.html", "character-info-13-gm-person.html"} <= names
    cli.cmd_characters(cfg, cli._parser().parse_args(["characters"]))
    out = capsys.readouterr().out
    assert "99 deleted" in " ".join(out.split()) and "Robin" in out and "1 deleted" in out
    assert "Miss Plain" in out  # a cast row whose name is plain text, and no posts


# ---- M5 follow-up: maps, rolls once, images ----

def test_map_page_without_options_adds_nothing_and_main_map_has_no_gamemap_parameter(cfg):
    class C:  # noqa
        game, base_url = "1", "https://rpol.net"
    t = discover.discover("game-info", b'<a href="/gameinfo.php?action=viewmap&amp;gi=1" title="See the map.">Game Map</a>',
                          "https://rpol.net/gameinfo.php?gi=1", C())
    assert [(x.kind, x.url) for x in t] == [("map", "https://rpol.net/gameinfo.php?action=viewmap&gi=1")]
    empty = b"<form method='post'><select name='gamemap'><option value='main'>--- select another map ---</option></select></form>"
    assert discover.discover("map", empty, t[0].url, C()) == []
    some = empty.replace(b"</select>", b"<option value='2'>Map/Image for group 2 </option></select>")
    assert [x.url for x in discover.discover("map", some, t[0].url, C())] == [
        "https://rpol.net/gameinfo.php?action=viewmap&gi=1&gamemap=2"]


def test_rolls_link_on_posts_is_one_task_per_character_whatever_the_timestamp(cfg):
    class C:  # noqa
        game, base_url = "1", "https://rpol.net"
    body = (b'<a href="/usermodules/profile.cgi?action=rolls&amp;gi=1&amp;ci=12&amp;timestamp=111#relevant_rolls">r</a>'
            b'<a href="/usermodules/profile.cgi?action=rolls&amp;gi=1&amp;ci=12&amp;timestamp=222#relevant_rolls">r</a>')
    ts = discover.discover("thread-page", body, "https://rpol.net/display.cgi?gi=1&ti=2&show=all", C())
    assert len([t for t in ts if t.kind == "rolls"]) == 1
    other = make_task("rolls", "https://rpol.net/usermodules/profile.cgi?action=rolls&gi=1&ci=12&timestamp=999")
    assert other.key == [t for t in ts if t.kind == "rolls"][0].key  # the timestamp is not part of the key


def test_image_addresses_skip_furniture_and_resolve_relative_paths():
    body = (b'<img src="/images/dark/scroll-up.svg"><img src="https://rpol.net/portraits/m/a.jpg" onError="x">'
            b"<img src='./games/1/misc/gamemap.png?77'><img src=\"https://example.org/p/pic.png\">"
            b'<img src="https://rpol.net/portraits/m/a.jpg"><img src="data:image/png;base64,AAAA">')
    assert discover.image_urls(body, "https://rpol.net/gameinfo.php?action=viewmap&gi=1", "https://rpol.net") == [
        "https://rpol.net/portraits/m/a.jpg", "https://rpol.net/games/1/misc/gamemap.png?77",
        "https://example.org/p/pic.png"]


def test_image_address_safety():
    from rpol_scrape import safety
    ok = ["https://rpol.net/portraits/m/a.jpg", "http://example.org/a.png", "https://i.imgur.com/x.jpg"]
    bad = ["http://localhost/a.png", "http://127.0.0.1/a.png", "http://192.168.1.5/a.png", "http://10.0.0.1/a.png",
           "http://169.254.169.254/latest", "http://[::1]/a.png", "http://intranet/a.png", "http://printer.local/a.png",
           "ftp://example.org/a.png", "file:///etc/passwd", "https://example.org:8443/a.png",
           "https://user:pw@example.org/a.png", "https://rpol.net/images/logo.gif", "https://example.org/a.png?delete=1"]
    assert all(safety.is_allowed_image(u) for u in ok)
    assert not any(safety.is_allowed_image(u) for u in bad), [u for u in bad if safety.is_allowed_image(u)]


def test_images_are_opt_in_fetched_once_stored_by_host_and_dead_links_do_not_stop_the_run(cfg, ready, jar, site):
    serve_support(ready)
    ready.pages["/display.cgi?gi=1&ti=9&date=222&msgpage=&show=all"] = page(ti=9, messages=make_thread(8, ti=9)).replace(
        "<section", f'<img src="{site.url}/portraits/m/a.jpg"><img src="{site.url}/dead/1.png"><img src="{site.url}/dead/2.png">'
        f'<img src="{site.url}/dead/3.png"><img src="{site.url}/dead/4.png"><img src="{site.url}/portraits/m/b.png"><section', 1)
    ready.binaries["/portraits/m/a.jpg"] = ("image/jpeg", b"\xff\xd8JPEG")
    ready.binaries["/portraits/m/b.png"] = ("image/png", b"\x89PNG")
    run_thread(cfg, jar, "9", "all")
    n = len(ready.requests)
    a = cli._parser().parse_args(["run", "--max-requests", "20"])
    cli.cmd_run(cfg, a, log=lambda m: None)
    assert not any("/portraits/" in p for p in ready.paths()[n:])  # opt-in
    code, logs = (lambda l: (cli.cmd_run(cfg, cli._parser().parse_args(["run", "--images", "--kinds", "image", "--max-requests", "20"]), log=l.append), l))([])
    assert code == 0, logs  # four dead links in a row did not end the run
    gdir = store.find_game_dir(cfg.raw_root, "1")
    host = [p for p in (gdir / "images").iterdir()][0]
    files = sorted(p.name.split("-", 1)[1] for p in host.iterdir())
    assert files == ["a.jpg", "b.png"]
    assert next(host.glob("*-a.jpg")).read_bytes() == b"\xff\xd8JPEG"
    n = len(ready.requests)
    cli.cmd_run(cfg, cli._parser().parse_args(["run", "--images", "--kinds", "image", "--max-requests", "20"]), log=lambda m: None)
    assert len(ready.requests) == n  # fetched once; dead links not retried either


def test_an_image_url_on_a_private_address_is_never_requested(cfg, ready, jar, site):
    ready.pages["/gameinfo.php?gi=1"] = "<html><a href='/login.cgi?specialaction=logout'>x</a><img src='http://127.0.0.1:9/x.png'></html>"
    cli.cmd_run(cfg, cli._parser().parse_args(["run", "--supporting", "--images", "--kinds", "game-info,image"]), log=lambda m: None)
    from rpol_scrape.client import Client
    assert Client(cfg, {"uid": "U", "read": "R"}).fetch_image("http://127.0.0.1:9/x.png").error == "address not allowed"


def test_popup_page_without_the_site_menu_is_accepted_but_a_login_form_is_not(cfg, ready, jar):
    serve_support(ready)
    ready.pages["/usermodules/profile.cgi?action=rolls&gi=1&ci=12&timestamp=555"] = "<html><body>12 rolls here</body></html>"
    code, logs = run_support(cfg, "--kinds", "my-character,rolls")
    assert code == 0, logs
    gdir = store.find_game_dir(cfg.raw_root, "1")
    assert (gdir / "pages/rolls-12-555.html").exists()
    (gdir / "pages/rolls-12-555.html").unlink()
    ready.pages["/usermodules/profile.cgi?action=rolls&gi=1&ci=12&timestamp=555"] = "<html><input type='password'></html>"
    code, logs = run_support(cfg, "--kinds", "rolls")
    assert code == runner.EXIT_LOGIN and "rolls" in logs[0] and "timestamp=555" in logs[0]
