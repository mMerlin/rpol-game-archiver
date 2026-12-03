"""B4: characters, supporting pages and images (generated fixtures only)."""
import base64
import json

from bs4 import BeautifulSoup

from rpol_build import cli as build_cli, images, records, site, tiddlers, wiki
from rpol_scrape import thread

from test_build import parse  # noqa: F401
from test_lists import lists_site  # noqa: F401  (fixture)
from test_sources import saved_thread  # noqa: F401
from test_thread import ready  # noqa: F401
from test_wiki import by_title, needs_cli, rec, tw_args

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=")


def page(content: str) -> str:
    return ("<html><head><title>x</title><script>bad()</script></head><body><header><h1>RolePlay onLine</h1></header>"
            "<nav id='sitenav'><a href='/login.cgi?specialaction=logout'>Logout</a></nav>"
            f"<section class='content'><a id='top'></a>{content}<a id='bottom'></a></section>"
            "<footer>Done in 0.1s</footer></body></html>")


def links(**kw):
    return site.Links("7", "https://rpol.example", post_title=tiddlers.post_title,
                      thread_title=tiddlers.thread_title, **kw)


# ---- the site's pages ----

def test_a_page_keeps_its_content_and_loses_the_site_furniture_and_form_controls():
    h = site.page_html("game-info", page("<div class='info_box'><b>Intro</b></div><form action='x'>"
                                         "<input name='a'><select><option>o</option></select>"
                                         "<textarea name='t'>keep &lt;this&gt;\n  text</textarea>"
                                         "<button>Go</button></form><script>x()</script>"))
    assert "<b>Intro</b>" in h and "RolePlay onLine" not in h and "Logout" not in h and "Done in" not in h
    assert "<input" not in h and "<select" not in h and "<button" not in h and "<form" not in h and "<script" not in h
    assert '<pre class="usergenerated">keep &lt;this&gt;\n  text</pre>' in h and "id=\"top\"" not in h


def test_cast_drops_the_hover_rows_and_a_description_keeps_only_its_body():
    cast = site.page_html("cast", page("<div>Pat<div class='hidden'>Send: <a href='/rmail.cgi?x'>rMail</a></div></div>"))
    assert "Pat" in cast and "rMail" not in cast
    desc = site.page_html("character-desc", page(
        "<div class='info_box'>Edit your <a href='/usermodules/profile.cgi?action=editdescription'>Description</a></div>"
        "<div class='info_table'><img class='portrait' src='/portraits/p.jpg'>Tall and quiet.</div>"))
    assert "Tall and quiet." in desc and "Edit your" not in desc and "portrait" in desc


def test_scratchpad_keeps_heading_text_and_save_time_only():
    h = site.page_html("scratchpad", page("<div class='info_box'><h3>ScratchPad for me</h3><form>"
                                          "<textarea>notes\n- one</textarea><span id='t1'>/</span>Full"
                                          "<div>Last saved 00:55, Monday, 26 December 2022.&nbsp; - <a href='?v'>View</a>"
                                          "</div></form></div>"))
    assert h == "<h3>ScratchPad for me</h3><pre class=\"usergenerated\">notes\n- one</pre><p>Last saved 00:55, Monday, 26 December 2022.</p>"


def test_character_information_fields_and_portrait():
    h = page("<div class='table'><div class='tr'><div class='td'> Character Name </div><div class='td'>Pat</div></div>"
             "<div class='tr'><div class='td'>Tag</div><div class='td'> player </div></div>"
             "<div class='tr'><div class='td'>Groups</div><div class='td'>05</div></div>"
             "<div class='tr'><div class='td'>Last Post</div><div class='td'>Fri 06 Feb</div></div></div>"
             "<img class='portrait' src='https://rpol.example/portraits/p.jpg'>")
    assert site.info_fields(h) == {"Character Name": "Pat", "Tag": "player", "Groups": "05", "Last Post": "Fri 06 Feb",
                                   "portrait": "https://rpol.example/portraits/p.jpg"}


# ---- links and images ----

def test_links_point_at_wiki_tiddlers_where_they_exist_and_at_the_site_otherwise():
    L = links(titles={"7/9", "7/9/3", "7/priv/4"}, char_titles={"12": "7/char/12"})
    t = L.target
    assert t("/gameinfo.php?action=viewdescription&gi=7&ci=12") == ("wiki", "7/char/12")
    assert t("/gameinfo.php?action=viewdescription&gi=7&ci=99")[0] == "url"  # not in this wiki
    assert t("/display.cgi?gi=7&ti=9&msgpage=2#3") == ("wiki", "7/9/3")
    assert t("/display.cgi?gi=7&ti=9&msgpage=2#8") == ("wiki", "7/9")  # message not in the wiki: its thread
    assert t("/display.cgi?gi=7&ti=4&priv=1&ci=12&msgpage=1#0") == ("wiki", "7/priv/4")
    assert t("/display.cgi?gi=7&ti=5#1") == ("url", "https://rpol.example/display.cgi?gi=7&ti=5#1")
    assert t("/display.cgi?gi=8&ti=9#3")[0] == "url"  # another game
    assert t("/game.php?gi=8") == ("url", "https://rpol.example/game.php?gi=8")
    assert t("http://elsewhere.example/a") == ("url", "http://elsewhere.example/a")
    for action in ("/rmail.cgi?gi=7&send2=12", "/message.cgi?gi=7&priv=1", "/usermodules/profile.cgi?gi=7",
                   "/usermodules/diceroller.cgi?gi=7", "/login.cgi?specialaction=logout", "/help/box.php?c=x"):
        assert t(action) == ("drop", None), action


def test_inline_html_rewrites_links_drops_actions_and_event_handlers(tmp_path):
    box = images.ImageBox("7", tmp_path, tmp_path)  # nothing saved
    L = links(titles={"7/9/3"}, char_titles={"12": "7/char/12"}, images=box)
    out = tiddlers.inline_html(
        "<a href='/display.cgi?gi=7&ti=9#3'>see <b>this</b></a> | "
        "<a href='/rmail.cgi?x' onclick='go()'>rMail</a> | <a href='#top'>up</a> "
        "<img src='/portraits/p.jpg' onError='np(this)'>", L)
    assert '<$link to="7/9/3">see <b>this</b></$link>' in out
    assert "| rMail |" in out and "onclick" not in out and "onerror" not in out.lower()
    assert '<a href="#top">up</a>' in out and 'src="https://rpol.example/portraits/p.jpg"' in out
    assert box.left_out == {"https://rpol.example/portraits/p.jpg": "not saved by the scraper"}


def write_images(bdir, raw, rows):
    """rows: (url, status, name or None, size or None)"""
    out = []
    for url, status, name, size in rows:
        if name and size is not None:
            (raw / "images").mkdir(parents=True, exist_ok=True)
            (raw / "images" / name).write_bytes(PNG + b"\0" * (size - len(PNG)) if size >= len(PNG) else PNG[:size])
        out.append({"url": url, "status": status, "file": f"images/{name}" if name else None,
                    "bytes": size, "note": None if status == 200 else f"http {status}"})
    records.write_jsonl(bdir / "images.jsonl", out)


def test_images_are_embedded_within_the_limits_and_the_rest_listed_with_the_reason(tmp_path):
    bdir, raw = tmp_path / "b", tmp_path / "r"
    bdir.mkdir()
    write_images(bdir, raw, [("u/a.png", 200, "aa-a.png", 100), ("u/big.png", 200, "bb-big.png", 900),
                             ("u/b.png", 200, "cc-b.png", 300), ("u/c.png", 200, "dd-c.png", 100),
                             ("u/dead.png", 404, None, None), ("u/gone.png", 200, "ee-gone.png", None),
                             ("u/x.tiff", 200, "ff-x.tiff", 80)])
    box = images.ImageBox("7", bdir, raw, max_bytes=500, budget=450, max_count=2)
    assert box.use("u/a.png") == ("7/img/aa-a.png", "image/png") and box.use("u/a.png") == ("7/img/aa-a.png", "image/png")
    assert box.use("u/big.png") is None and "per-image limit" in box.left_out["u/big.png"]
    assert box.use("u/b.png") == ("7/img/cc-b.png", "image/png")
    assert box.use("u/c.png") is None and "total budget" in box.left_out["u/c.png"]
    assert box.use("u/dead.png") is None and box.left_out["u/dead.png"] == "failed when saved (http 404)"
    assert box.use("u/gone.png") is None and "saved file missing" in box.left_out["u/gone.png"]
    assert box.use("u/x.tiff") is None and "unknown image type" in box.left_out["u/x.tiff"]
    assert box.use("u/none.png") is None and box.left_out["u/none.png"] == "not saved by the scraper"
    t = box.tiddlers()
    assert [x["title"] for x in t] == ["7/img/aa-a.png", "7/img/cc-b.png"] and t[0]["type"] == "image/png"
    assert base64.b64decode(t[0]["text"]) == (raw / "images/aa-a.png").read_bytes() and t[0]["source-url"] == "u/a.png"
    rep = box.report()
    assert rep["embedded"] == 2 and rep["embedded_bytes"] == 400 and len(rep["left_out"]) == 6
    small = images.ImageBox("7", bdir, raw, max_count=1)
    small.use("u/a.png")
    assert small.use("u/b.png") is None and "count limit" in small.left_out["u/b.png"]
    off = images.ImageBox("7", bdir, raw, enabled=False)
    assert off.use("u/a.png") is None and "--no-images" in off.left_out["u/a.png"]


def test_the_post_parser_records_the_portrait_beside_a_post():
    div = BeautifulSoup(
        "<div class='message'><div class='messagedetails'><span class='messageauthor'>Old Name</span>"
        "<a class='characterportrait' href='/gameinfo.php?action=viewdescription&gi=7&ci=12'>"
        "<img class='portrait-thumb' src='https://rpol.example/portraits/p.jpg'></a></div>"
        "<div class='messageheader'><li>msg #4</li></div><div class='messagebody'>hi</div></div>",
        "html.parser").div
    m = thread._message(div)
    assert (m.msg, m.ci, m.author, m.portrait) == (4, "12", "Old Name", "https://rpol.example/portraits/p.jpg")


def test_a_post_meta_shows_the_portrait_from_the_post_or_its_character():
    chars = {"12": {"sidebar_portrait": "https://rpol.example/portraits/c.jpg"}}
    m = by_title(tiddlers.post_tiddlers("7", rec(), set(), chars))["7/9/1/meta"]
    assert m["portrait"] == "https://rpol.example/portraits/c.jpg" and 'src="https://rpol.example/portraits/c.jpg"' in m["text"]
    m = by_title(tiddlers.post_tiddlers("7", rec(sidebar_portrait="https://rpol.example/portraits/p.jpg"), set(), chars))
    assert m["7/9/1/meta"]["portrait"].endswith("p.jpg")
    assert "<img" not in by_title(tiddlers.post_tiddlers("7", rec(), set(), {}))["7/9/1/meta"]["text"]


# ---- the whole-game tiddlers from records and raw pages ----

DICE = page(
    "<div class='info_box diceroller'><form><fieldset><legend>Step 1</legend><select name='d'><option>1</option>"
    "</select><button>Roll the Dice</button></fieldset></form></div><script>x()</script>"
    "<br><div class='info_box'><a href='/usermodules/diceroller.cgi?gi=7'>Refresh the dice log</a></div>"
    "<div class='info_box'><p style='margin-left: 2em'>10:00, Sat 30 Mar 2024: <span class='red'>Secret Roll:</span> "
    "Me rolled 11 using 16d6. &ndash;&nbsp;<span class='link-colour'>[roll=1.2.3]</span></p>"
    "<p style='margin-left: 2em'>09:00, Fri 29 Mar 2024: Pat rolled 3 successes using 6d6.&nbsp; sprint.</p>"
    "<p style='margin-left: 2em'>08:00, Fri 29 Mar 2024: Sam failed (no successes) using 1d6.</p></div>"
    "<div class='info_box med'><a href='/usermodules/diceroller.cgi?gi=7'>Refresh the dice log</a></div>")


def test_the_dice_log_keeps_the_public_rolls_without_the_form_links_or_secret_rolls():
    h, n, secret = site.dice_log(DICE)
    assert (n, secret) == (2, 1) and "Pat rolled 3" in h and "Sam failed" in h
    assert "Secret Roll" not in h and "Me rolled" not in h and "Roll the Dice" not in h and "Refresh" not in h
    assert "<select" not in h and "x()" not in h and site.page_html("dice-roller", DICE) == h
    assert site.dice_log(page("<b>no log here</b>")) == ("", 0, 0)
    t = tiddlers.page_tiddler("7", {"kind": "dice-roller", "url": "u", "file": "f"}, DICE)
    assert t["caption"] == "Dice log" and "2 roll(s), newest first" in t["text"] and "1 secret roll(s)" in t["text"]


def game_fixture(tmp_path):
    bdir, raw = tmp_path / "build", tmp_path / "raw"
    (bdir / "posts" / "public").mkdir(parents=True)
    (raw / "pages").mkdir(parents=True)
    records.write_jsonl(bdir / "threads.jsonl", [
        {"scope": "public", "ti": "9", "title": "Topic", "activity": "2020-01-01 10:00", "replies": 1},
        {"scope": "public", "ti": "10", "title": "Other", "activity": "2021-01-01 10:00", "replies": 0}])
    records.write_jsonl(bdir / "posts" / "public" / "9-topic.jsonl", [
        rec(msg=1, pos=1, body="<a href='/display.cgi?gi=7&ti=9#2'>next</a>", body_type="html", body_source="html"),
        rec(msg=2, pos=2, ci="", author="Nobody")])
    records.write_jsonl(bdir / "posts" / "public" / "10-other.jsonl", [rec(ti="10", msg=1, pos=1, ci="13", author="Sam")])
    records.write_jsonl(bdir / "characters.jsonl", [
        {"ci": "12", "name": "Pat", "status": "current", "role": "player", "posts": 1, "other_names": ["Nobody"],
         "sidebar_portrait": "https://rpol.example/portraits/p.png", "desc_file": "pages/d12.html", "info_file": "pages/i12.html"},
        {"ci": "13", "name": "Sam", "status": "deleted", "role": "", "posts": 1, "other_names": [],
         "sidebar_portrait": "https://rpol.example/portraits/p.png"},
        {"ci": "", "name": "Nobody", "status": "no-character-id", "posts": 1}])
    (raw / "pages" / "d12.html").write_text(page("<div class='info_table'><img class='portrait' src='/portraits/p.png'>Pat is <b>tall</b>.</div>"))
    (raw / "pages" / "i12.html").write_text(page("<div class='tr'><div class='td'>Tag</div><div class='td'>player</div></div>"
                                                 "<div class='tr'><div class='td'>Groups</div><div class='td'>05</div></div>"))
    (raw / "pages" / "info.html").write_text(page("<div class='info_box'>About the game. <a href='/gameinfo.php?action=viewdescription&gi=7&ci=12'>Pat</a></div>"))
    (raw / "pages" / "pad.html").write_text(page("<h3>Pad</h3><textarea>secret notes</textarea>"))
    (raw / "pages" / "dice.html").write_text(DICE)
    (raw / "pages" / "map.html").write_text(page("<b>There is no Main Game Map</b>"))
    records.write_jsonl(bdir / "pages.jsonl", [
        {"kind": "game-info", "ids": {}, "url": "u1", "file": "pages/info.html"},
        {"kind": "scratchpad", "ids": {}, "url": "u2", "file": "pages/pad.html"},
        {"kind": "dice-roller", "ids": {}, "url": "u3", "file": "pages/dice.html"},
        {"kind": "map", "ids": {"gamemap": "main", "title": "main"}, "url": "u4", "file": "pages/map.html"},
        {"kind": "character-desc", "ids": {"ci": "12"}, "url": "u5", "file": "pages/d12.html"}])
    write_images(bdir, raw, [("https://rpol.example/portraits/p.png", 200, "aa-p.png", 70)])
    return bdir, raw


def test_a_whole_game_has_every_character_its_description_the_pages_and_the_images(tmp_path):
    bdir, raw = game_fixture(tmp_path)
    box = images.ImageBox("7", bdir, raw)
    items, counts = tiddlers.build_tiddlers(bdir, "7", [("public", "10"), ("public", "9")], raw_dir=raw,
                                            base_url="https://rpol.example", images=box, pages=True)
    t = by_title(items + box.tiddlers())
    pat = t["7/char/12"]
    assert (pat["tag"], pat["groups"], pat["description"]) == ("player", "05", "7/char/12/description")
    assert "{{7/char/12/description}}" in pat["text"]
    assert "<img" not in pat["text"]  # no portrait in the header: the description shows it
    assert "[[7/img/aa-p.png]get[text]" in t["7/char/13"]["text"]  # no description: the header shows it
    assert "[[Nobody|7/char/name/Nobody]]" in pat["text"]  # also posted as
    assert '<$link to="7/9">' in pat["text"] and ": 1 post(s)" in pat["text"]
    assert "Pat is <b>tall</b>." in t["7/char/12/description"]["text"]
    assert "[[7/img/aa-p.png]get[text]addprefix[data:image/png;base64,]]" in t["7/char/12/description"]["text"]
    assert t["7/char/13"]["status"] == "deleted" and "7/char/name/Nobody" in t
    assert "7/img/aa-p.png" in t and box.report()["embedded"] == 1
    cast = t["7/cast"]["text"]
    assert cast.index("In the cast") < cast.index("Deleted characters") < cast.index("no character id")
    assert '<$link to="7/char/12">' in t["7/page/game-info"]["text"]
    assert t["7/page/scratchpad"]["tags"] == "page private" and "secret notes" in t["7/page/scratchpad"]["text"]
    assert t["7/page/game-info"]["tags"] == "page" and "7/page/map/main" in t
    dice = t["7/page/dice-roller"]
    assert dice["tags"] == "page" and (dice["entries"], dice["secret-left-out"]) == ("2", "1") and "Pat rolled 3" in dice["text"]
    assert counts["pages_skipped"] == [] and counts["pages"] == 4 and counts["private_pages"] == 1
    assert '<$link to="7/9/2">next</$link>' in t["7/9/1/body"]["text"]  # a message link inside a post body
    assert t["7/9/2/meta"]["text"].count("7/char/name/Nobody") == 1  # a name with no id links to its tiddler
    start = tiddlers.start_tiddler("7", "G", [("public", "9")], {}, False, counts["page_list"])["text"]
    assert "* [[Characters|7/cast]]" in start and "* [[ScratchPad|7/page/scratchpad]] (private)" in start
    assert start.startswith("! G\n\n") and "<h" not in start and "<p>" not in start
    assert "only the account that saved them" in start


def test_a_partial_build_has_every_character_listing_only_its_threads_and_the_pages(tmp_path):
    bdir, raw = game_fixture(tmp_path)
    items, counts = tiddlers.build_tiddlers(bdir, "7", [("public", "10")], raw_dir=raw, pages=True)
    t = by_title(items)
    assert {"7/char/12", "7/char/13", "7/char/name/Nobody"} <= set(t)
    assert '<$link to="7/10">' in t["7/char/13"]["text"] and "7/9" not in t["7/char/12"]["text"].split("Threads")[-1]
    assert "7/page/game-info" in t and counts["pages"] == 4
    items, counts = tiddlers.build_tiddlers(bdir, "7", [("public", "9")], raw_dir=raw, pages=True, private_pages=False)
    assert "7/page/scratchpad" not in by_title(items) and "pages/pad.html" in counts["pages_skipped"]


@needs_cli
def test_embedded_images_and_wiki_links_render_in_the_built_wiki(tmp_path):
    bdir, raw = game_fixture(tmp_path)
    box = images.ImageBox("7", bdir, raw)
    items, _ = tiddlers.build_tiddlers(bdir, "7", [("public", "9")], raw_dir=raw, base_url="https://rpol.example",
                                       images=box, pages=True)
    wiki.write_folder(tmp_path / "w", items + box.tiddlers(), "t", ["7/start"])
    h = wiki.render(tmp_path / "w", "7/char/12/description", tmp_path / "o")
    assert 'src="data:image/png;base64,' + base64.b64encode((raw / "images/aa-p.png").read_bytes()).decode() + '"' in h
    h = wiki.render(tmp_path / "w", "7/9/1/body", tmp_path / "o")
    assert 'href="#7%2F9%2F2"' in h and ">next</a>" in h
    h = wiki.render(tmp_path / "w", "7/9/1/meta", tmp_path / "o")
    assert 'class="rpol-portrait"' in h and "data:image/png;base64," in h


@needs_cli
def test_the_build_command_writes_a_report_with_the_images_and_pages(cfg, saved_thread):
    parse(cfg)
    bdir = records.build_dir(cfg)
    logs = []
    assert build_cli.cmd_build(cfg, tw_args(thread=None, name=None, no_images=True), log=logs.append) == 0
    rep = json.loads((cfg.data_dir / "out" / bdir.name / f"{bdir.name}.report.json").read_text())
    assert rep["posts"]["total"] == 8 and rep["images"]["embedded"] == 0 and "limits" in rep["images"]
    assert any(l.startswith("images: 0 embedded") for l in logs) and any("build report in" in l for l in logs)
