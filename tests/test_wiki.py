import json
import re
from pathlib import Path
from urllib.parse import unquote
from argparse import Namespace

import pytest

from rpol_build import cli as build_cli, records, tiddlers, wiki
from rpol_scrape import layout, runner

from test_build import parse, posts  # noqa: F401
from test_lists import lists_site  # noqa: F401  (fixture)
from test_sources import form, run_sources, saved_thread, serve_sources  # noqa: F401
from test_thread import ready  # noqa: F401

try:
    wiki.find_cli()
    HAVE_CLI = True
except wiki.WikiError:
    HAVE_CLI = False
needs_cli = pytest.mark.skipif(not HAVE_CLI, reason="TiddlyWiki is not installed (npm install in node/)")


def rec(msg=1, pos=1, **kw):
    r = {"game": "7", "scope": "public", "ti": "9", "thread_title": "Topic", "msg": msg, "pos": pos, "ci": "12",
         "author": "Pat", "posts_count": 100, "posted": "Wed 24 Jun 2026 at 01:20", "subject": "Re: Topic",
         "edited": "", "rolls": [], "flags": [], "gap": [], "body": "[b]hi[/b]", "body_type": "rubb",
         "body_source": "quote", "raw_file": "x"}
    r.update(kw)
    return r


def by_title(items):
    return {t["title"]: t for t in items}


# ---- pure tiddler building ----

def test_a_post_becomes_a_wrapper_a_meta_and_a_body_tiddler_with_filterable_fields():
    chars = {"12": {"sidebar_role": "player", "sidebar_bio": ["Line one", "Line two"]}}
    items = by_title(tiddlers.post_tiddlers("7", rec(), set(), chars))
    assert set(items) == {"7/9/1", "7/9/1/meta", "7/9/1/body"}
    w, m, b = items["7/9/1"], items["7/9/1/meta"], items["7/9/1/body"]
    assert w["tags"] == "post public" and (w["thread"], w["msg"], w["pos"], w["ci"]) == ("9", "1", "1", "12")
    assert w["subject"] == "Re: Topic" and w["posts-count"] == "100" and "edited" not in w  # empty fields are left out
    assert "{{7/9/1/meta}}" in w["text"] and "{{7/9/1/body}}" in w["text"] and "type" not in w  # wikitext wrapper
    assert b["type"] == "text/x-rubb" and b["text"] == "[b]hi[/b]" and b["body-source"] == "quote"
    # the role and tagline come from the character when the post does not carry its own
    assert m["sidebar-role"] == "player" and m["bio-1"] == "Line one" and m["bio-2"] == "Line two"
    assert 'to="7/char/12"' in m["text"]


def test_a_post_that_carries_its_own_sidebar_values_overrides_the_character():
    items = by_title(tiddlers.post_tiddlers("7", rec(sidebar_role="NPC", sidebar_bio=["hurt 1/10"]), set(),
                                            {"12": {"sidebar_role": "player", "sidebar_bio": ["fine"]}}))
    assert items["7/9/1/meta"]["sidebar-role"] == "NPC" and items["7/9/1/meta"]["bio-1"] == "hurt 1/10"
    assert "bio-2" not in items["7/9/1/meta"]


def test_private_titles_and_repeated_numbers_get_their_own_titles():
    a = tiddlers.post_tiddlers("7", rec(scope="private"), set(), {})
    assert a[0]["title"] == "7/priv/9/1" and a[0]["tags"] == "post private"
    two = [tiddlers.post_tiddlers("7", rec(msg=3, pos=p), {3}, {})[0]["title"] for p in (3, 4)]
    assert two == ["7/9/3~3", "7/9/3~4"]
    assert tiddlers.thread_title("7", "private", "9") == "7/priv/9" and tiddlers.character_title("7", "12") == "7/char/12"


def test_html_bodies_get_the_html_type_and_roll_tokens_get_their_details_with_brackets_escaped():
    h = tiddlers.post_tiddlers("7", rec(body="<b>x</b>", body_type="html", body_source="html"), set(), {})[2]
    assert h["type"] == "text/vnd.tiddlywiki" and h["text"] == tiddlers.HTML_RULES + '<div class="rpol"><b>x</b></div>'
    r = rec(body="roll [roll=15.64.12] and [roll=99.1.12] and [roll=15.64.12:kept]",
            rolls=[{"id": "15.64.12", "tip": "Total [a] done"}])
    t = tiddlers.post_tiddlers("7", r, set(), {})[2]["text"]
    assert t == "roll [roll=15.64.12:Total [a&#93; done] and [roll=99.1.12] and [roll=15.64.12:kept]"


def test_fields_and_filters_need_no_escaping_of_awkward_text_because_views_are_used():
    r = rec(author='A "quoted" <b> & name', subject="[[x]] ''y''")
    w = tiddlers.post_tiddlers("7", r, set(), {})[0]
    assert w["author"] == 'A "quoted" <b> & name' and "quoted" not in w["text"] and "[[x]]" not in w["text"]
    t = tiddlers.thread_tiddler("7", {"scope": "public", "ti": "9", "title": "T", "closed": True, "replies": 3})
    assert "field:scope[public]field:thread[9]nsort[pos]" in t["text"] and t["closed"] == "yes"
    with pytest.raises(AssertionError):
        tiddlers.thread_tiddler("7", {"scope": "public", "ti": "9]x", "title": "T"})


# ---- the real wiki build (needs the tiddlywiki CLI) ----

def tw_args(**kw):
    return Namespace(**{"thread": "9", "scope": None, "name": "t", "no_converted": False, "no_images": False,
                        "image_max_kb": 2048, "image_budget_mb": 50, "image_max_count": 2000,
                        "exclude_scope": None, "exclude_thread": None, **kw})


@needs_cli
def test_build_makes_a_wiki_file_with_the_plugin_the_tiddlers_and_a_rendering_post(cfg, saved_thread):
    serve_sources(saved_thread)
    run_sources(cfg, "--max-requests", "20")
    parse(cfg)
    logs = []
    assert build_cli.cmd_build(cfg, tw_args(), log=logs.append) == 0 and "wrote" in logs[0]
    out = cfg.data_dir / "out" / records.build_dir(cfg).name
    store = {t["title"]: t for t in wiki.read_store(out / "t.html")}
    assert "$:/plugins/philduby/rubb" in store and store["$:/DefaultTiddlers"]["text"] == "[[1/start]]"
    assert {"1/9", "1/9/1", "1/9/1/meta", "1/9/1/body", "1/9/8/body", "1/char/12"} <= set(store)
    assert store["1/9/1/body"]["type"] == "text/x-rubb" and store["1/9/1/body"]["text"] == "[i]source 1[/i]"
    html = wiki.render(out / "work-t", "1/9", out / "r")
    assert "<i>source 1</i>" in html and "<details>" in html and "Pat" in html and html.index("#1") < html.index("#2")


@needs_cli
def test_posts_without_a_source_are_html_tiddlers(cfg, saved_thread):
    parse(cfg)
    assert build_cli.cmd_build(cfg, tw_args(), log=lambda *_: None) == 0
    out = cfg.data_dir / "out" / records.build_dir(cfg).name
    store = {t["title"]: t for t in wiki.read_store(out / "t.html")}
    body = store["1/9/4/body"]
    assert body["type"] == "text/vnd.tiddlywiki" and body["body-source"] == "html" and "Hello." in body["text"]
    html = wiki.render(out / "work-t", "1/9", out / "r")
    assert "<iframe" not in html and html.count('<div class="rpol">') == 8 and "Hello." in html


def test_inline_html_decodes_attribute_values_closes_tags_and_keeps_wiki_syntax_literal():
    out = tiddlers.inline_html('<span class="o">a &amp; {{x}} [[y]] \'\'z\'\'<br>\n<a href="/p?a=1&amp;b=2" class=k>l</a>'
                               '<img src=u.png alt="q&quot;r"></i><b>open<!-- c --></span>')
    assert out == (tiddlers.HTML_RULES + '<div class="rpol"><span class="o">a &amp; {{x}} [[y]] \'\'z\'\'<br/>\n'
                   '<a href="/p?a=1&b=2" class="k">l</a><img src="u.png" alt=\'q"r\'/><b>open</b></span></div>')


@needs_cli
def test_blank_lines_right_after_an_opening_tag_are_not_turned_into_paragraphs(tmp_path):
    src = "\n\n<pre>\n\n\n  art \\\n\n\n    done</pre>"
    wiki.write_folder(tmp_path / "w", [{"title": "b", "type": "text/vnd.tiddlywiki", "text": tiddlers.inline_html(src)}],
                      "t", ["b"])
    html = wiki.render(tmp_path / "w", "b", tmp_path / "o")
    assert "<p>" not in html.replace("<p><div", "") and "<pre>\n\n\n  art \\\n\n\n    done</pre>" in html


@needs_cli
def test_inline_html_renders_inline_with_the_markup_intact(tmp_path):
    src = '<span style="color:red">hi</span> {{x}} [[y]] <a href="/p?a=1&amp;b=2">l</a><br/>\nnext &lt;tag&gt;'
    wiki.write_folder(tmp_path / "w", [{"title": "b", "type": "text/vnd.tiddlywiki", "text": tiddlers.inline_html(src)}],
                      "t", ["b"])
    html = wiki.render(tmp_path / "w", "b", tmp_path / "o")
    assert "<iframe" not in html and '<div class="rpol">' in html
    assert "{{x}} [[y]]" in html and 'href="/p?a=1&amp;b=2"' in html and "next &lt;tag&gt;" in html and "<br>" in html


@needs_cli
def test_build_reports_an_unknown_thread_and_missing_records(cfg, saved_thread):
    logs = []
    assert build_cli.cmd_build(cfg, tw_args(), log=logs.append) == 1 and "run `rpol-build parse`" in logs[0]
    parse(cfg)
    logs.clear()
    assert build_cli.cmd_build(cfg, tw_args(thread="5"), log=logs.append) == 1 and "no such thread" in logs[0]


@needs_cli
@pytest.mark.parametrize("wrapper", ["", "text/vnd.tiddlywiki", "text/x-rubb", "text/plain", "text/html"])
@pytest.mark.parametrize("body", ["text/x-rubb", "text/html"])
def test_wrapper_type_by_body_type_table(tmp_path, wrapper, body):
    """Only an untyped or wikitext wrapper transcludes; the transcluded tiddler's own type picks its renderer."""
    items = [{"title": "meta", "type": "text/plain", "text": "META"},
             {"title": "body", "type": body, "text": "[b]bold[/b]" if body == "text/x-rubb" else "<b>bold</b>"},
             {"title": "W", "text": "<details><summary>S</summary>{{meta}}</details>{{body}}",
              **({"type": wrapper} if wrapper else {})}]
    wiki.write_folder(tmp_path / "w", items, "t", ["W"])
    html = wiki.render(tmp_path / "w", "W", tmp_path / "o")
    shown = unquote(html)  # a text/html wrapper is shown inside a data: URL
    transcludes = wrapper in ("", "text/vnd.tiddlywiki")
    assert ("META" in shown) == transcludes and ("{{body}}" in shown) == (not transcludes)
    if transcludes:
        assert ("<b>bold</b>" in html and "rubb-post" in html) if body == "text/x-rubb" else ("<iframe" in html)


@needs_cli
def test_crlf_in_a_source_renders_like_lf(tmp_path):
    items = [{"title": "a", "type": "text/x-rubb", "text": "one\r\ntwo\nthree"}]
    wiki.write_folder(tmp_path / "w", items, "t", ["a"])
    html = wiki.render(tmp_path / "w", "a", tmp_path / "o")
    assert "\r" not in html and "one<br>\ntwo<br>\nthree" in html


def test_the_base_wiki_is_package_data_next_to_the_code():
    """It must ship inside the installed package, not be found by walking up to a repository folder."""
    assert wiki.BASE_WIKI.parent == Path(wiki.__file__).resolve().parent / "data" and wiki.BASE_WIKI.is_file()
    assert any(t["title"].startswith("$:/plugins/") for t in wiki.base_tiddlers())
