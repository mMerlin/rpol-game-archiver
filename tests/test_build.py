import json
import socket

import pytest

from rpol_build import cli as build_cli, records
from rpol_scrape import layout, runner, store
from rpol_scrape.client import Client

from test_lists import lists_site  # noqa: F401  (fixture)
from test_sources import form, lines as source_lines, run_sources, saved_thread, serve_sources  # noqa: F401
from test_thread import _all_url, ready, run_thread  # noqa: F401
from thread_html import message, page


def parse(cfg, **kw):
    st = runner.open_stores(cfg)[layout.GAME]
    return records.parse(cfg, st, **kw)


def posts(cfg, ti="9"):
    d = records.build_dir(cfg) / "posts/public"
    f = next(d.glob(f"{ti}-*.jsonl"))
    return {r["pos"]: r for r in records.read_jsonl(f)}


# ---- small pieces ----

def test_rolls_are_found_by_the_token_in_the_span_and_the_tip_is_unescaped():
    h = ("a <span style='x' data-tip='Missing, cannot find the roll.' class='helphover'>[roll=15.64.14613]</span> b "
         '<span class="helphover" data-tip="12:00: Pat rolled 3 &amp; more">[roll=16.1.7]</span> '
         "<span class='helphover' data-tip='spoiler'>not a roll</span>")
    assert records.rolls_in(h) == [{"id": "15.64.14613", "tip": "Missing, cannot find the roll."},
                                   {"id": "16.1.7", "tip": "12:00: Pat rolled 3 & more"}]


def test_dedupe_keeps_differing_copies_and_drops_identical_ones():
    from rpol_scrape.thread import parse_page
    msgs = parse_page(page(messages=[message(1), message(2), message(2), message(3), message(3, body="Other")]).encode()).messages
    kept, same, differ = records._dedupe([(m, "f") for m in msgs])
    assert [m.msg for m, _ in kept] == [1, 2, 3, 3] and same == [2] and differ == [3]


# ---- records from saved pages ----

def test_posts_carry_source_html_fields_and_where_the_body_came_from(cfg, saved_thread):
    serve_sources(saved_thread)
    run_sources(cfg, "--max-requests", "3")  # posts 1, 2 and 3 only
    rep = parse(cfg)
    r = posts(cfg)
    assert len(r) == 8 and rep["scopes"]["public"]["posts"] == 8
    assert (r[1]["body_source"], r[1]["body_type"]) == ("quote", "rubb") and r[1]["body"] == "[i]source 1[/i]"
    assert (r[2]["body_source"], r[2]["body"]) == ("edit", "[i]source 2[/i]")
    assert (r[4]["body_source"], r[4]["body_type"]) == ("html", "html") and "Hello." in r[4]["body"]
    assert "html" not in r[1]  # the rendered HTML stays in the raw file; `body` holds it when there is no source
    one = r[3]
    assert one["author"] == "Pat" and one["ti"] == "9" and one["scope"] == "public"
    assert one["posts_count"] == 100 and one["subject"] == "Re: Topic" and one["raw_file"].endswith("all.html")
    # the site's own post actions and the author's sidebar profile are not repeated on every post
    assert not {"links", "sidebar_role", "sidebar_bio", "_sidebar", "profile"} & set(one)  # constant sidebar data is on the character
    assert rep["scopes"]["public"]["source:edit"] == 1 and rep["scopes"]["public"]["source:quote"] == 2
    assert rep["scopes"]["public"]["source:html"] == 5


def test_repeats_gaps_ambiguous_sources_and_rolls(cfg, ready, jar):
    roll = "<span style='x' data-tip='Missing, cannot find the roll.' class='helphover'>[roll=15.64.9]</span>"
    msgs = [message(1), message(2, body=roll), message(2, body=roll), message(3), message(3, body="Other"),
            message(6)]  # 2 repeats identically; 3 appears twice with different text; 4 and 5 are gone
    ready.pages[_all_url(9, 222)] = page(ti=9, messages=msgs)
    assert run_thread(cfg, jar, "9", "all")[0] == 0
    ready.pages["/message.cgi?gi=1&ti=9&q=3&pos=0"] = form("&lt;quote Pat&gt;which?&lt;/quote&gt;")
    ready.pages["/message.cgi?gi=1&ti=9&q=1&pos=0"] = form("&lt;quote Pat&gt;one&lt;/quote&gt;")
    run_sources(cfg, "--max-requests", "20")
    rep = parse(cfg)
    r = posts(cfg)
    assert [x["msg"] for x in r.values()] == [1, 2, 3, 3, 6]  # one copy of 2, both copies of 3
    assert "duplicate-same" in r[2]["flags"] and "duplicate-differs" in r[3]["flags"] and "duplicate-differs" in r[4]["flags"]
    assert r[5]["gap"] == [4, 5] and "gap-before" in r[5]["flags"] and r[3]["gap"] == []
    assert r[3]["body_source"] == "html" and r[4]["body_source"] == "html"  # the link cannot tell the two apart
    assert "source-ambiguous" in r[3]["flags"]
    assert r[1]["body"] == "one"
    assert r[2]["rolls"] == [{"id": "15.64.9", "tip": "Missing, cannot find the roll."}]
    c = rep["scopes"]["public"]
    assert c["posts"] == 5 and c["identical_repeats_dropped"] == 1 and c["rolls"] == 1


def test_parse_is_deterministic_prunes_old_files_and_a_partial_run_does_not(cfg, saved_thread):
    serve_sources(saved_thread)
    run_sources(cfg, "--max-requests", "20")
    parse(cfg)
    out = records.build_dir(cfg)
    snap = {p.name: p.read_bytes() for p in out.rglob("*.jsonl")}
    stray = out / "posts/public/77-old.jsonl"
    stray.write_text("{}\n")
    parse(cfg, only_scope="public")
    assert stray.exists()  # partial: nothing pruned
    parse(cfg)
    assert not stray.exists()
    assert {p.name: p.read_bytes() for p in out.rglob("*.jsonl")} == snap


def test_parse_needs_no_network(cfg, saved_thread, monkeypatch):
    serve_sources(saved_thread)
    run_sources(cfg, "--max-requests", "20")

    def refuse(*a, **k):
        raise AssertionError("the build tried to open a connection")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    parse(cfg)
    assert len(posts(cfg)) == 8


def test_characters_threads_and_pages_records(cfg, saved_thread):
    parse(cfg)
    out = records.build_dir(cfg)
    chars = records.read_jsonl(out / "characters.jsonl")
    assert sorted(c["ci"] for c in chars) == ["12"] and chars[0]["status"] == "unknown" and chars[0]["name"] == "Pat" and chars[0]["posts"] == 8
    t = records.read_jsonl(out / "threads.jsonl")
    assert chars[0]["sidebar_role"] == "player" and chars[0]["sidebar_bio"] == ["Tagline one", "Tagline two"]
    assert chars[0]["sidebar_varies"] == []
    assert len(t) == 1 and t[0]["ti"] == "9" and t[0]["posts"] == 8 and t[0]["saved_mode"] == "all"
    assert t[0]["scope"] == "public" and "details" not in t[0]


def test_check_command_agrees_with_the_scraper_report(cfg, saved_thread):
    serve_sources(saved_thread)
    run_sources(cfg, "--max-requests", "20")
    parse(cfg)
    logs = []
    assert build_cli.cmd_check(cfg, runner.open_stores(cfg)[layout.GAME], log=logs.append) == 0
    assert all(l.startswith("ok:") for l in logs) and len(logs) == 5


def test_a_sidebar_field_that_changes_stays_on_the_posts_and_one_that_does_not_goes_to_the_character(cfg, ready, jar):
    # eight posts, as the list says (a shorter thread would be set aside as truncated)
    msgs = [message(i, posts=4 + i, role="player" if i <= 2 else "NPC") for i in range(1, 9)]
    ready.pages[_all_url(9, 222)] = page(ti=9, messages=msgs)
    assert run_thread(cfg, jar, "9", "all")[0] == 0
    parse(cfg)
    r = posts(cfg)
    assert [r[i]["sidebar_role"] for i in (1, 2, 3, 8)] == ["player", "player", "NPC", "NPC"] and "sidebar_bio" not in r[1]
    c = records.read_jsonl(records.build_dir(cfg) / "characters.jsonl")[0]
    assert c["sidebar_bio"] == ["Tagline one", "Tagline two"] and "sidebar_role" not in c
    assert c["sidebar_varies"] == ["sidebar_role"]


def test_a_partial_run_writes_only_its_post_files(cfg, saved_thread):
    parse(cfg)
    out = records.build_dir(cfg)
    before = {n: (out / n).read_bytes() for n in ("threads.jsonl", "characters.jsonl", "build-report.json")}
    rep = parse(cfg, only_threads=["9"])
    assert rep["partial"] and {n: (out / n).read_bytes() for n in before} == before


def test_jsonl_lines_with_unicode_line_separators_inside_strings_are_read_back(tmp_path):
    rows = [{"body": "a\u2028b\x85c\x0cd"}, {"body": "plain"}]
    records.write_jsonl(tmp_path / "x.jsonl", rows)
    assert records.read_jsonl(tmp_path / "x.jsonl") == rows


def test_eol_drops_a_cr_only_when_a_lf_follows_it():
    assert records.eol("a\r\nb\r\n\nc\nd") == "a\nb\n\nc\nd"
    assert records.eol("x\ry") == "x\ry"  # a CR that is not before a LF is left alone (none exist in the data)
