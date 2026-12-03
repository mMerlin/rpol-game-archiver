import json

import pytest

from rpol_build import check, cli as build_cli, convert, records, survey, tiddlers, wiki

from test_build import parse  # noqa: F401
from test_lists import lists_site  # noqa: F401  (fixture)
from test_sources import saved_thread  # noqa: F401
from test_thread import ready  # noqa: F401
from test_wiki import needs_cli, tw_args

NOTE = '<span class="systemmessage" title="Message information.">This message was last edited by the GM at 01:47.</span>'


# ---- the converter (no wiki needed) ----

@pytest.mark.parametrize("html,rubb", [
    ("plain<br/>\n", "plain"),
    ("a<br/>\n<br/>\nb<br/>\n", "a\n\nb"),
    ("a<br/><br/>\nb<br/>", "a\n\nb"),
    ("x &amp; y &lt;z&gt;<br/>", "x & y <z>"),
    ("two\xa0 spaces and\xa0 \xa0three<br/>", "two  spaces and   three"),
    ('<span class="orange">o</span> <span class="darkgreen">g</span><br/>', "<orange>o</orange> <darkgreen>g</darkgreen>"),
    ('<span class="sm">s</span><span class="mono">m</span><span class="cursive">c</span><br/>',
     "<small>s</small><tt>m</tt><cursive>c</cursive>"),
    ("<b>b</b><i>i</i><u>u</u><s>s</s><sup>p</sup><sub>q</sub><br/>", "<b>b</b><i>i</i><u>u</u><s>s</s><sup>p</sup><sub>q</sub>"),
    ("a<br/>\n<hr/><br/>\nb<br/>", "a\n<hr>\nb"),
    ('<div class="center">mid</div><br/>', "<center>mid</center>"),
    ('<div style="width: 95%;" class="center m-a med"><div class="tal"><b>Pat:</b></div>'
     '<div class="quote tal">said</div></div><br/>', "<quote Pat>said</quote>"),
    ('<div class="center m-a med" style="width: 95%;"><div class="tal"><b>quote:</b></div>'
     '<div class="quote tal">said</div></div><br/>', "<quote>said</quote>"),
    ("<ul><li> one</li><li> two</li></ul><br/>", "[list][*] one[*] two[/list]"),
    ('<a rel="nofollow" href="http://x.org/a?b=1&amp;c=2">http://x.org/a?b=1&amp;c=2</a><br/>', "http://x.org/a?b=1&c=2"),
    ('<a href="http://x.org/">link</a><br/>', '<a href="http://x.org/">link</a>'),
    ('<a data-lightbox="images-msg-4" href="https://x.org/p.jpg"><img alt="" src="https://x.org/p.jpg"/></a><br/>',
     '<img src="https://x.org/p.jpg">'),
    ('<pre class="usergenerated">\n\n  a\n  b\n</pre><br/>', "<pre>  a\n  b</pre>"),
])
def test_each_understood_construct_converts(html, rubb):
    assert convert.to_rubb(html)[0] == rubb


def test_the_edit_note_and_the_final_break_are_not_part_of_the_post():
    text, info = convert.to_rubb(f"hello<br/>\n{NOTE}")
    assert text == "hello" and info["edit_note"] is True
    assert convert.to_rubb("hello<br/>\n")[1]["edit_note"] is False


@pytest.mark.parametrize("html,why", [
    ('<span class="private" title="Private Message.">[Private to X: y]</span>', "private line"),
    ('<span class="helphover" data-tip="t" style="border-bottom: 1px dotted #e95000;">[roll=1.2.3]</span>', "dice roll"),
    ('<span class="blue" title="x">t</span>', "span.blue"),
    ('<i class="link-colour">[5 blank lines suppressed]</i>', "i.link-colour"),
    ('<font color="red">t</font>', "<font>"),
    ("<b>never closed", "never closed"),
    ("stray</i>", "stray"),
    ('<div class="center m-a med"><div class="tal">no bold</div><div class="quote tal">q</div></div>', "quote header"),
    ('<a rel="x" href="u" target="_blank">t</a>', "<a>"),
    ("<ul><li>a</li>text</ul>", "list content"),
])
def test_anything_not_understood_is_refused_with_its_name(html, why):
    with pytest.raises(convert.Unsupported) as e:
        convert.to_rubb(html)
    assert why in str(e.value)


# ---- the render check (needs the tiddlywiki CLI) ----

def test_comparison_ignores_layout_but_not_content():
    site = '<span class="orange" >a</span><br/><br/>\nb<br/>'
    plugin = '<p><p><div class="rubb-post">\n<span class="orange">a</span><br>\n<br>\nb<br>\n</div></p></p>'
    assert check.compare(site, plugin) is None
    assert "orange" in check.compare(site, plugin.replace("orange", "red"))
    assert check.compare(site, plugin.replace(">a<", ">A<")) is not None


@needs_cli
def test_a_conversion_is_accepted_only_when_the_plugin_renders_the_same_html():
    posts = {
        "ok": '<span class="orange">o &amp; o</span><br/>\nnext<br/>\n<br/>\n' + NOTE,
        "list": "<ul><li> a</li><li> b</li></ul><br/>",
        "typed-tag": "typed &lt;b&gt;literally&lt;/b&gt;<br/>",  # the site showed the text; RUBB would make it bold
        "private": '<span class="private" title="Private Message.">[Private to X: y]</span><br/>',
    }
    res = check.check_conversions(posts)
    assert res["ok"]["status"] == "converted" and res["ok"]["rubb"] == "<orange>o & o</orange>\nnext\n" \
        and res["ok"]["edit_note"] is True
    assert res["list"]["status"] == "converted"
    assert res["typed-tag"]["status"] == "fallback" and "render differs" in res["typed-tag"]["reasons"][0]
    assert res["private"]["status"] == "fallback" and "private line" in res["private"]["reasons"][0]


@needs_cli
def test_the_pair_catalogue_counts_matches_and_differences_per_construct():
    html_ok = '<span class="orange">x</span><br/>\n'
    pairs = {("public", "9", 1): ("<orange>x</orange>", html_ok),
             ("public", "9", 2): ("<orange>x</orange>", html_ok.replace("x", "y")),   # the page shows something else
             ("public", "9", 3): ("[Private to GM: hidden]", "<br/>\n"),                 # the page shows nothing
             ("public", "9", 4): ("plain", "plain<br/>\n")}
    out = check.catalogue(pairs)
    assert out["posts"] == {"match": 2, "differ": 2}
    assert out["constructs"]["orange"] == {"posts": 2, "match": 1, "differ": 1}
    assert out["constructs"]["[private (viewer-dependent)"]["differ"] == 1
    assert out["constructs"]["(plain text)"]["match"] == 1
    assert out["notes"]["source has text the page does not show"] == 1 and out["samples"]["orange"][0]["key"][2] == 2


# ---- records, survey and the build ----

def test_survey_counts_constructs_in_the_posts_without_a_source(cfg, saved_thread):
    parse(cfg)
    data = survey.survey(records.build_dir(cfg))
    assert data["posts"] == 8 and {r["name"] for r in data["tag"]} >= {"br"}
    assert next(r for r in data["tag"] if r["name"] == "br")["posts"] == 8
    assert "8 posts have no RUBB source" in survey.lines(data)[0]


def test_rendered_bodies_come_in_the_order_and_numbering_of_the_records(cfg, saved_thread):
    from rpol_scrape import layout, runner
    parse(cfg)
    st = runner.open_stores(cfg)[layout.GAME]
    got = list(records.rendered_bodies(cfg, st))
    recs = [r for f in sorted((records.build_dir(cfg) / "posts/public").glob("9-*.jsonl")) for r in records.read_jsonl(f)]
    assert [(g[2], g[3]) for g in got] == [(r["pos"], r["msg"]) for r in recs] and "Hello." in got[0][4]


@needs_cli
def test_convert_then_build_uses_converted_bodies_and_marks_the_others(cfg, saved_thread, monkeypatch):
    parse(cfg)
    bdir = records.build_dir(cfg)
    rows = records.read_jsonl(bdir / "conversions.jsonl")
    assert rows == []  # not run yet
    logs = []
    assert build_cli.cmd_convert(cfg, build_cli._parser().parse_args(["convert"]), log=logs.append) == 0
    rows = records.read_jsonl(bdir / "conversions.jsonl")
    assert len(rows) == 8 and all(r["status"] == "converted" for r in rows) and "8 of 8 converted" in "".join(logs)
    # make one post unconvertible, as if the render check had refused it
    rows[3].update(status="fallback", reasons=["render differs at token 2: x"])
    del rows[3]["rubb"]
    records.write_jsonl(bdir / "conversions.jsonl", rows)
    assert build_cli.cmd_build(cfg, tw_args(thread=None, name=None), log=lambda *_: None) == 0
    out = cfg.data_dir / "out" / bdir.name
    store = {t["title"]: t for t in wiki.read_store(out / f"{bdir.name}.html")}
    assert store["1/9/1/body"]["type"] == "text/x-rubb" and store["1/9/1/body"]["body-source"] == "converted"
    assert store["1/9/1/body"]["text"].strip() == "Hello."
    assert store["1/9/4/body"]["type"] == "text/vnd.tiddlywiki" and store["1/9/4/body"]["body-source"] == "html-fallback"
    assert store["1/9/4"]["convert-note"].startswith("render differs")
    assert store["1/9/1"]["body-source"] == "converted"


@needs_cli
def test_a_whole_game_build_is_named_after_the_game_has_a_start_page_and_the_rpol_styles(cfg, saved_thread):
    parse(cfg)
    bdir = records.build_dir(cfg)
    logs = []
    assert build_cli.cmd_build(cfg, tw_args(thread=None, name=None), log=logs.append) == 0
    out = cfg.data_dir / "out" / bdir.name
    store = {t["title"]: t for t in wiki.read_store(out / f"{bdir.name}.html")}
    assert store["$:/DefaultTiddlers"]["text"] == "[[1/start]]" and "1/start" in store
    assert "1 public and 0 private" in store["1/start"]["text"] and "private" not in store["1/start"]["text"].split("<h2>")[0].lower().replace("0 private", "")
    css = store["$:/rpol/styles"]
    assert css["type"] == "text/css" and "$:/tags/Stylesheet" in css["tags"]
    assert ".rpol .orange" in css["text"] and ".rubb-post" not in css["text"] and "/*" not in css["text"]
    assert store["$:/SiteSubtitle"]["text"].startswith("1 public + 0 private threads, 8 posts")
    assert build_cli.cmd_build(cfg, tw_args(name=None), log=logs.append) == 0
    assert (out / f"{bdir.name}-thread-9.html").exists()
    assert build_cli.cmd_build(cfg, tw_args(name=None, scope="public"), log=logs.append) == 0
    assert (out / f"{bdir.name}-public-thread-9.html").exists()


def test_the_start_page_warns_when_private_threads_are_included():
    t = tiddlers.start_tiddler("7", "Game", [("public", "1"), ("private", "2")], {}, False)
    assert "holds private threads" in t["text"] and "1 public and 1 private" in t["text"]
    p = tiddlers.start_tiddler("7", "Game", [("public", "1")], {}, True)
    assert "holds private threads" not in p["text"] and "partial archive" in p["text"]


# ---- thread list: notice prefix and order ----

def test_activity_gives_a_sortable_time_and_finds_the_year_from_the_weekday():
    a = records.activity
    assert a("07:31, Sat 02 Oct 2021") == "2021-10-02 07:31" and a("10:00, Thu 03 Sept 2020") == "2020-09-03 10:00"
    assert a("01:10, Wed 24 June") == "2026-06-24 01:10"  # 24 June is a Wednesday in 2026
    assert a("01:10, Wed 24 June", ref_year=2025) == "2020-06-24 01:10"  # the latest earlier year that fits
    assert a("") == "" and a("not a time") == ""
    assert records.posted_activity("Fri 6 Sep 2019 at 09:54") == "2019-09-06 09:54" and records.posted_activity("") == ""


@needs_cli
def test_the_start_page_lists_notices_first_then_the_newest_activity_first_with_a_notice_prefix(tmp_path):
    def t(ti, title, act, notice=False):
        return {"scope": "public", "ti": ti, "title": title, "activity": act, "notice": notice, "replies": 1}
    threads = [t("1", "Old", "2011-01-01 10:00"), t("2", "Newest", "2026-06-24 01:10"), t("3", "Rules", "2018-09-20 05:18", True),
               t("4", "Middle", "2020-03-01 12:00"), t("5", "Same time as middle", "2020-03-01 12:00"), t("6", "No time", "")]
    items = [tiddlers.thread_tiddler("7", x) for x in threads]
    assert next(i for i in items if i["thread"] == "3")["display-title"] == "Notice: Rules"
    items.append(tiddlers.start_tiddler("7", "G", [("public", x["ti"]) for x in threads], threads, False))
    wiki.write_folder(tmp_path / "w", items, "t", ["7/start"])
    html = wiki.render(tmp_path / "w", "7/start", tmp_path / "o")
    order = [x for x in ("Notice: Rules", "Newest", "Same time as middle", "Middle", "Old", "No time") if x in html]
    assert sorted(range(6), key=lambda i: html.index(order[i])) == list(range(6)) and len(order) == 6
