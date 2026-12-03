"""B5: choosing and leaving out threads, views and saved filters, the final report, reruns."""
import json
import re
from argparse import Namespace

from rpol_build import cli as build_cli, records, tiddlers, wiki

from test_build import parse  # noqa: F401
from test_lists import lists_site  # noqa: F401  (fixture)
from test_sources import saved_thread  # noqa: F401
from test_thread import ready  # noqa: F401
from test_wiki import by_title, needs_cli, rec, tw_args

THREADS = [{"scope": s, "ti": ti} for s, ti in (("public", "5"), ("public", "9"), ("private", "9"), ("private", "60"))]


def sel(**kw):
    a = Namespace(**{"thread": None, "scope": None, "exclude_scope": None, "exclude_thread": None, "name": None, **kw})
    return build_cli.select_threads(THREADS, a), build_cli.output_name("1-game", a, build_cli.select_threads(THREADS, a)[0])


def test_threads_are_chosen_and_left_out_by_scope_and_id():
    assert sel() == (([("private", "9"), ("private", "60"), ("public", "5"), ("public", "9")], []), "1-game")
    assert sel(exclude_scope="private")[0] == ([("public", "5"), ("public", "9")], [])
    assert sel(exclude_scope="private")[1] == "1-game-no-private"
    assert sel(exclude_thread="9")[0][0] == [("private", "60"), ("public", "5")]  # a bare id: both scopes
    (got, _), name = sel(exclude_thread="private/9,60")
    assert got == [("public", "5"), ("public", "9")] and name == "1-game-without-private-9-60"
    assert sel(thread="9", exclude_scope="public")[0][0] == [("private", "9")]
    assert sel(thread="9,5", scope="public")[1] == "1-game-public-thread-9-5"
    assert sel(exclude_thread="7")[0][1] == ["no such thread to exclude: 7"]
    assert sel(exclude_thread="secret/9")[0][1] == ["no such thread to exclude: secret/9"]
    assert sel(thread="9", exclude_thread="9")[0][1] == ["no threads left to build"]
    assert sel(thread="8")[0][1] == ["no such thread in the records: 8"]
    assert build_cli.is_partial(Namespace(thread=None, scope=None, exclude_scope=None, exclude_thread="9"))


def test_posts_carry_the_fields_the_views_sort_and_filter_on():
    w = by_title(tiddlers.post_tiddlers("7", rec(scope="private"), set(), {"12": {"ci": "12", "name": "Pat"}}))["7/priv/9/1"]
    assert (w["character"], w["in-thread"], w["when"]) == ("7/char/12", "7/priv/9", "2026-06-24 01:20")
    w = by_title(tiddlers.post_tiddlers("7", rec(ci="", author="Nobody"), set(), {"Nobody": {"ci": "", "name": "Nobody"}}))
    assert w["7/9/1"]["character"] == "7/char/name/Nobody"


def test_saved_filters_and_the_views_page():
    f = tiddlers.filter_tiddlers()
    assert all(t["tags"] == "$:/tags/Filter" and t["filter"].startswith("[") and t["description"].startswith("RPoL: ")
               for t in f)
    assert {"[tag[private]]", "[tag[post]field:body-source[html-fallback]]"} <= {t["filter"] for t in f}
    v = tiddlers.views_tiddler("7")
    assert v["title"] == "7/views" and "$:/state/rpol/7/view/character" in v["text"]
    assert v["text"].startswith("\\procedure rpol-posts(filter)\n") and "\\end\n" in v["text"]
    assert not re.search(r"\d{3,}", v["text"].replace("200", ""))  # no ids of a real game in the examples


@needs_cli
def test_builds_are_byte_identical_on_rerun_and_the_report_is_complete(cfg, saved_thread):
    parse(cfg)
    bdir = records.build_dir(cfg)
    out = cfg.data_dir / "out" / bdir.name
    logs = []
    assert build_cli.cmd_build(cfg, tw_args(thread=None, name=None), log=logs.append) == 0
    first = (out / f"{bdir.name}.html").read_bytes()
    rep = json.loads((out / f"{bdir.name}.report.json").read_text())
    parse(cfg)  # records rewritten from the raw files
    assert build_cli.cmd_build(cfg, tw_args(thread=None, name=None), log=logs.append) == 0
    assert (out / f"{bdir.name}.html").read_bytes() == first
    assert json.loads((out / f"{bdir.name}.report.json").read_text()) == rep
    assert rep["posts"]["total"] == 8 and rep["selection"]["threads"] == ["public/9"] and not rep["selection"]["partial"]
    assert rep["private_content"] == {"threads": 0, "posts": 0, "pages": 0}
    assert rep["versions"]["tiddlywiki_base"] and rep["versions"]["rubb_plugin"]
    assert len(rep["sha256"]) == 64 and rep["tiddlers"] > 8 * 3
    assert any(line == "private content: none" for line in logs)
    store = {t["title"]: t for t in wiki.read_store(out / f"{bdir.name}.html")}
    assert "1/views" in store and "$:/rpol/filters/private" in store and "1/cast" in store
    rcp = store.get("$:/config/philduby/rubb/PrivateToRecipients")
    assert (rcp is None) == (rep["private_recipients"] == 0)
    assert "* [[Posts by character|1/views]]" in store["1/start"]["text"]


@needs_cli
def test_leaving_out_the_only_thread_is_refused_and_the_views_page_renders(cfg, saved_thread, tmp_path):
    parse(cfg)
    logs = []
    assert build_cli.cmd_build(cfg, tw_args(thread=None, name=None, exclude_scope="public"), log=logs.append) == 1
    assert logs[-1] == "no threads left to build"
    assert build_cli.cmd_build(cfg, tw_args(thread=None, name="v"), log=logs.append) == 0
    work = cfg.data_dir / "out" / records.build_dir(cfg).name / "work-v"
    posts = json.loads((work / "tiddlers" / "posts.json").read_text())
    char = next(t["character"] for t in posts if "post" in (t.get("tags") or "").split() and t.get("character"))
    (work / "tiddlers" / "state.json").write_text(json.dumps([{"title": "$:/state/rpol/1/view/character", "text": char}]))
    h = wiki.render(work, "1/views", tmp_path / "o")
    n = sum(1 for t in posts if t.get("character") == char and "post" in (t.get("tags") or "").split())
    assert f"<p>{n} post(s), oldest first.</p>" in h and h.count("<li>") >= n


def test_the_private_recipients_list_is_gm_then_the_cast_sorted_as_the_site_sorts():
    chars = [{"ci": "1", "name": "skye", "status": "current"}, {"ci": "2", "name": "Davin", "status": "current"},
             {"ci": "3", "name": "Mr. Box", "status": "current"}, {"ci": "4", "name": "Gone", "status": "deleted"},
             {"ci": "", "name": "Nobody", "status": "no-character-id"}, {"ci": "5", "name": "GM", "status": "current"}]
    t = tiddlers.recipients_tiddler(chars)
    assert t == {"title": "$:/config/philduby/rubb/PrivateToRecipients", "text": "GM\nDavin\nMr. Box\nskye\n"}
    assert tiddlers.recipients_tiddler([c for c in chars if c["status"] != "current"]) is None


def test_names_from_the_site_go_into_wikitext_unchanged_or_as_literal_text():
    assert tiddlers._text("Casey (Sam)") == "Casey (Sam)"
    for s in ("Game 2: Night & Day", "Mr. Box"):
        assert tiddlers._text(s) == s
    for s in ("ScratchPad", "a -- b", "''bold''", "x &amp; y", "see http://x", "* star", "{{t}}", "<b>"):
        assert tiddlers._text(s) == f'<$text text="""{s}"""/>'
    assert tiddlers._link("Characters", "7/cast") == "[[Characters|7/cast]]"
    assert tiddlers._link("a|b", "7/cast") == '<$link to="7/cast"><$text text="""a|b"""/></$link>'
    assert tiddlers._link("[x]", "7/cast").startswith('<$link to="7/cast">')


def test_post_parts_carry_their_part_and_the_summary_links_the_body():
    w, m, b = tiddlers.post_tiddlers("7", rec(), set(), {"12": {"ci": "12", "name": "Pat"}})
    assert (w["rpol-part"], m["rpol-part"], b["rpol-part"]) == ("post", "meta", "body")
    assert w["text"].startswith("<details><summary>[[msg #1|7/9/1/body]] · ")
    assert "[[" not in b["text"] and "rpol" not in b["text"]  # the body stays the post's own text


def test_the_nav_template_is_a_view_template_shown_only_on_post_parts():
    t = tiddlers.nav_template()
    assert t["tags"] == "$:/tags/ViewTemplate" and t["list-before"] == "$:/core/ui/ViewTemplate/body"
    assert "<%if [<currentTiddler>has[rpol-part]] %>" in t["text"] and t["text"].rstrip().endswith("<%endif%>")


@needs_cli
def test_posts_link_to_the_ones_before_and_after_in_thread_order_and_the_bar_renders(cfg, saved_thread, tmp_path):
    parse(cfg)
    assert build_cli.cmd_build(cfg, tw_args(thread=None, name="n"), log=lambda *_: None) == 0
    work = cfg.data_dir / "out" / records.build_dir(cfg).name / "work-n"
    posts = [t for t in json.loads((work / "tiddlers" / "posts.json").read_text()) if t.get("rpol-part") == "post"]
    posts.sort(key=lambda t: int(t["pos"]))
    assert "prev" not in posts[0] and "next" not in posts[-1]
    assert all(a["next"] == b["title"] and b["prev"] == a["title"] for a, b in zip(posts, posts[1:]))
    mid = posts[1]["title"]
    (work / "tiddlers" / "probe.json").write_text(json.dumps([{"title": "probe", "text":
        f'<$tiddler tiddler="{mid}/body"><$transclude tiddler="$:/rpol/templates/nav"/></$tiddler>'}]))
    h = wiki.render(work, "probe", tmp_path / "o")
    assert f'href="#{posts[0]["title"].replace("/", "%2F")}%2Fbody"' in h and "rpol-nav-here" in h
    assert f'href="#{posts[2]["title"].replace("/", "%2F")}%2Fbody"' in h
    (work / "tiddlers" / "probe.json").write_text(json.dumps([{"title": "probe", "text":
        '<$tiddler tiddler="1/cast"><$transclude tiddler="$:/rpol/templates/nav"/></$tiddler>'}]))
    assert "rpol-nav" not in wiki.render(work, "probe", tmp_path / "o2")
    (work / "tiddlers" / "probe.json").write_text(json.dumps([{"title": "probe", "text":
        '<$tiddler tiddler="1/9"><$transclude tiddler="$:/rpol/templates/nav"/></$tiddler>'}]))
    h = wiki.render(work, "probe", tmp_path / "o3")
    assert 'href="#1%2Fstart"' in h and "rpol-nav-off" in h  # the only thread: up, but no neighbours


def test_threads_step_through_each_start_page_list_and_go_up_to_the_start_page():
    def t(scope, ti, act, notice=False):
        return tiddlers.thread_tiddler("7", {"scope": scope, "ti": ti, "title": f"T{ti}", "activity": act, "notice": notice})
    made = [t("public", "1", "2011-01-01 10:00"), t("public", "2", "2026-06-24 01:10"), t("public", "3", "2018-09-20 05:18", True),
            t("private", "4", "2020-01-01 00:00")]
    assert [x["thread"] for x in tiddlers.in_list_order(made, "public")] == ["3", "2", "1"]
    nav = tiddlers.nav_template()["text"]
    assert "<%elseif [<currentTiddler>tag[thread]has[game]] %>" in nav and "addsuffix[/start]" in nav
    assert tiddlers.start_tiddler("7", "My Game", [], [], False)["caption"] == "My Game"
