import json

import pytest

from rpol_scrape import cli, inventory, runner, sources, store, thread
from rpol_scrape.client import Client

from test_lists import lists_site  # noqa: F401  (fixture)
from test_thread import _all_url, ready, run_thread  # noqa: F401  (fixtures and helpers)
from thread_html import message, page

BASE = "https://rpol.net"


def form(text, subject=None, extra=""):
    subj = f"<input name='subject' value='{subject}'>" if subject is not None else ""
    return ("<html><a href='/login.cgi?specialaction=logout'>x</a><form method='post' action='message.cgi'>"
            f"{subj}<textarea id='messagetext' name='message'>{text}</textarea>{extra}</form></html>")


def pages_for(msgs, mode="all"):
    return {(mode, None): ({}, thread.parse_page(page(messages=msgs).encode()))}


# ---- planning ----

def test_plan_own_posts_use_edit_others_use_quote_and_closed_threads_skip_quotes():
    msgs = [message(1), message(2, own=True), message(3)]
    plan_open = sources.plan_thread(pages_for(msgs), closed=False, base=BASE)
    assert [(i.msg, i.via) for i in plan_open] == [(1, "quote"), (2, "edit"), (3, "quote")]
    assert plan_open[1].url == f"{BASE}/message.cgi?gi=1&ti=9&mi=2&priv=&pos=0"
    plan_closed = sources.plan_thread(pages_for(msgs), closed=True, base=BASE)
    assert [(i.msg, i.via) for i in plan_closed] == [(1, "none"), (2, "edit"), (3, "none")]
    assert "closed thread" in plan_closed[0].reason


def test_plan_never_uses_a_delete_link_or_any_unexpected_parameter():
    assert sources.safe_source_url("/message.cgi?action=delete&gi=1&ti=9&mi=2&priv=", BASE) is None
    assert sources.safe_source_url("/message.cgi?gi=1&ti=9&mi=2&priv=&pos=0&action=x", BASE) is None
    assert sources.safe_source_url("/message.cgi?gi=1&ti=9&pos=0", BASE) is None  # no post named
    assert sources.safe_source_url("/rmail.cgi?gi=1&q=3", BASE) is None
    assert sources.safe_source_url("https://evil.example/message.cgi?gi=1&q=3", BASE) is None
    assert sources.safe_source_url("/message.cgi?gi=1&ti=9&q=3&pos=0", BASE).endswith("q=3&pos=0")
    # a private quote link carries more parameters and is accepted
    assert sources.safe_source_url("/message.cgi?gi=1&ti=7&q=0&priv=1&reply=yes&subject=Re%3A X&ci=5&pos=0", BASE)


def test_plan_same_number_on_two_messages_requests_only_the_first():
    msgs = [message(1), message(2), message(2, body="Other"), message(4)]
    items = sources.plan_thread(pages_for(msgs), closed=False, base=BASE)
    assert [(i.msg, i.via) for i in items] == [(1, "quote"), (2, "quote"), (2, "none"), (4, "quote")]
    assert "ambiguous" in items[2].reason


def test_plan_identical_repeat_is_planned_once():
    msgs = [message(1), message(2), message(2), message(3)]
    assert [i.msg for i in sources.plan_thread(pages_for(msgs), False, BASE)] == [1, 2, 3]


# ---- reading the form ----

def test_form_source_is_unescaped_and_one_leading_newline_dropped():
    body = form("\n[b]Hi[/b] &amp; &lt;quote Pat&gt; &quot;x&quot;&#39;\nline 2\n", subject="Re: A &amp; B").encode()
    f = sources.parse_form(body)
    assert f["source"] == "[b]Hi[/b] & <quote Pat> \"x\"'\nline 2\n" and f["subject"] == "Re: A & B"


def test_form_without_textarea_gives_the_visible_text_as_the_reason():
    f = sources.parse_form(b"<html><script>var x=1;</script><p>Sorry, this thread is closed.</p></html>")
    assert f == {"source": None, "reason": "Sorry, this thread is closed."}


def test_quote_wrapper_is_removed_and_plain_text_is_left_alone():
    assert sources.unwrap_quote("<quote Pat Q>Hello\nthere</quote>\n") == "Hello\nthere"
    assert sources.unwrap_quote("<quote>x</quote>") == "x"
    assert sources.unwrap_quote("\n<quote A>\n\n\nx  \n\n</quote>\n") == "x"
    assert sources.unwrap_quote("plain <quote A>inner</quote> trailing") == "plain <quote A>inner</quote> trailing"
    assert sources.unwrap_quote("<quote A>one <quote B>two</quote> three</quote>") == "one <quote B>two</quote> three"


# ---- the file ----

def test_jsonl_is_append_only_last_line_wins_and_a_torn_line_is_ignored_then_repaired(tmp_path):
    p = tmp_path / "t" / sources.FILE
    sources.append_line(p, {"msg": 1, "status": "ok", "source": "a"})
    sources.append_line(p, {"msg": 2, "status": "no-source"})
    sources.append_line(p, {"msg": 2, "status": "ok", "source": "b"})
    with open(p, "ab") as f:
        f.write(b'{"msg": 3, "status": "o')  # a run died mid-write
    assert {m: l["status"] for m, l in sources.read_lines(p).items()} == {1: "ok", 2: "ok"}
    sources.append_line(p, {"msg": 3, "status": "ok", "source": "c"})
    assert sorted(sources.read_lines(p)) == [1, 2, 3]
    assert len(p.read_text().splitlines()) == 5  # nothing rewritten: the torn line stays, new line starts fresh


# ---- running (against the local fake site) ----

def serve_sources(site, own=(2, 5), n=8):
    for i in range(1, n + 1):
        text = f"[i]source {i}[/i]"
        if i in own:
            site.pages[f"/message.cgi?gi=1&ti=9&mi={i}&priv=&pos=0"] = form(f"\n{text}", subject=f"Re: Topic {i}")
        else:
            site.pages[f"/message.cgi?gi=1&ti=9&q={i}&pos=0"] = form(f"&lt;quote Pat&gt;{text}&lt;/quote&gt;")


@pytest.fixture
def saved_thread(cfg, ready, jar):
    msgs = [message(i, ti=9, own=i in (2, 5)) for i in range(1, 9)]
    ready.pages[_all_url(9, 222)] = page(ti=9, messages=msgs)
    assert run_thread(cfg, jar, "9", "all")[0] == 0
    return ready


def run_sources(cfg, *args):
    logs = []
    code = cli.cmd_sources(cfg, cli._parser().parse_args(["sources", "--thread", "9", *args]), log=logs.append)
    return code, logs


def lines(cfg):
    gdir = store.find_game_dir(cfg.raw_root, "1")
    return sources.read_lines(next((gdir / "threads/public").glob("9-*")) / sources.FILE)


def test_sources_run_saves_one_line_per_post_and_resumes_without_repeating(cfg, saved_thread):
    serve_sources(saved_thread)
    before = len(saved_thread.requests)
    code, logs = run_sources(cfg, "--max-requests", "3")
    assert code == 0 and "max-requests" in logs[-1] and len(saved_thread.requests) - before == 3
    code, logs = run_sources(cfg, "--max-requests", "50")
    assert code == 0 and "stopped: done" in logs[-1] and len(saved_thread.requests) - before == 8  # 3 + 5, none twice
    got = lines(cfg)
    assert sorted(got) == list(range(1, 9)) and all(l["status"] == "ok" for l in got.values())
    assert got[2]["via"] == "edit" and got[2]["source"] == "[i]source 2[/i]" and got[2]["subject"] == "Re: Topic 2"
    assert got[3]["via"] == "quote" and got[3]["source"] == "[i]source 3[/i]" and got[3]["post_author"]
    assert "raw" not in got[3] and "quote_author" not in got[3]
    assert all("post_author" in g for g in got.values())
    n = len(saved_thread.requests)
    run_sources(cfg)
    assert len(saved_thread.requests) == n


def test_sources_only_ever_get_message_forms_never_delete_or_post(cfg, saved_thread):
    serve_sources(saved_thread)
    before = len(saved_thread.requests)
    run_sources(cfg, "--max-requests", "50")
    asked = saved_thread.paths()[before:]
    assert asked and all(p.startswith("/message.cgi?gi=1&ti=9&") and ("&q=" in p or "&mi=" in p) for p in asked)
    assert not any("action=" in p or "delete" in p for p in asked)


def test_sources_closed_thread_form_is_recorded_not_retried_unless_asked(cfg, saved_thread):
    serve_sources(saved_thread)
    saved_thread.pages["/message.cgi?gi=1&ti=9&q=3&pos=0"] = "<html><a href='/login.cgi?specialaction=logout'>x</a>Sorry, this thread is closed.</html>"
    run_sources(cfg, "--max-requests", "50")
    l3 = lines(cfg)[3]
    assert l3["status"] == "no-source" and "closed" in l3["reason"] and "source" not in l3
    n = len(saved_thread.requests)
    run_sources(cfg)
    assert len(saved_thread.requests) == n
    saved_thread.pages["/message.cgi?gi=1&ti=9&q=3&pos=0"] = form("&lt;quote Pat&gt;now open&lt;/quote&gt;")
    run_sources(cfg, "--retry-failed")
    assert len(saved_thread.requests) == n + 1 and lines(cfg)[3]["source"] == "now open"


def test_sources_transient_error_is_not_recorded_so_it_is_asked_again(cfg, saved_thread):
    serve_sources(saved_thread)
    saved_thread.overrides["/message.cgi?gi=1&ti=9&q=4&pos=0"] = (500, b"oops")
    run_sources(cfg, "--max-requests", "50")
    assert 4 not in lines(cfg) and len(lines(cfg)) == 7
    del saved_thread.overrides["/message.cgi?gi=1&ti=9&q=4&pos=0"]
    run_sources(cfg)
    assert lines(cfg)[4]["status"] == "ok"


def test_sources_login_page_stops_the_run_and_saves_nothing(cfg, saved_thread):
    serve_sources(saved_thread)
    saved_thread.pages["/message.cgi?gi=1&ti=9&q=1&pos=0"] = "<html><input type='password'></html>"
    code, logs = run_sources(cfg)
    assert code == runner.EXIT_LOGIN and "login check failed" in logs[0] and 1 not in lines(cfg)


def test_sources_closed_thread_posts_are_noted_without_any_request(cfg, ready, jar):
    # thread 8 is closed in the list fixture; its posts are all by other authors here
    ready.pages[_all_url(8, 333)] = page(ti=8, messages=[message(i, ti=8) for i in range(1, 986)])
    run_thread(cfg, jar, "8", "all")
    before = len(ready.requests)
    a = cli._parser().parse_args(["sources", "--thread", "8"])
    cli.cmd_sources(cfg, a, log=lambda m: None)
    assert len(ready.requests) == before
    gdir = store.find_game_dir(cfg.raw_root, "1")
    got = sources.read_lines(next((gdir / "threads/public").glob("8-*")) / sources.FILE)
    assert len(got) == 985 and {l["status"] for l in got.values()} == {"none"}


def test_sources_dry_run_counts_and_writes_nothing(cfg, saved_thread):
    serve_sources(saved_thread)
    n = len(saved_thread.requests)
    code, logs = run_sources(cfg, "--dry-run")
    assert "8 request(s) pending" in logs[0] and len(saved_thread.requests) == n and lines(cfg) == {}


def test_status_reports_post_sources(cfg, saved_thread):
    from rpol_scrape import cli
    serve_sources(saved_thread)
    logs = []
    cli.cmd_status(cfg, log=logs.append)
    assert any(l.startswith("post sources: 0 collected") and "8 still to request" in l for l in logs)
    run_sources(cfg)
    logs = []
    cli.cmd_status(cfg, log=logs.append)
    assert any(l.startswith("post sources: 8 collected") and "0 still to request" in l for l in logs)
