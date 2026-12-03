import json

from rpol_scrape import store
from rpol_scrape.plan import make_task


def test_slug_basic_and_special_characters():
    assert store.slug("The Storm Breaks!") == "the-storm-breaks"
    assert store.slug("Café Ünïcode / Ñ") == "cafe-unicode-n"
    assert store.slug("a/b\\c\x00d") == "a-b-c-d"


def test_slug_emoji_empty_and_long():
    assert store.slug("🎲🎲") == ""
    assert store.slug("") == "" and store.slug(None) == ""
    s = store.slug("word " * 30)
    assert len(s) <= 40 and not s.endswith("-")
    assert len(store.slug("x" * 200)) == 40


def test_slug_is_deterministic_and_safe():
    for t in ["../../etc/passwd", "CON", ".hidden", "a b", "日本語"]:
        s = store.slug(t)
        assert s == store.slug(t)
        assert "/" not in s and "\x00" not in s and not s.startswith(".")


def test_key_ignores_date_and_param_order():
    a = store.canonical_key("https://rpol.net/display.cgi?gi=1&ti=2&date=111&msgpage=3")
    b = store.canonical_key("https://rpol.net/display.cgi?msgpage=3&date=999&ti=2&gi=1")
    assert a == b
    assert store.canonical_key("https://rpol.net/display.cgi?gi=1&ti=2&msgpage=&show=all") != a
    assert store.canonical_key("https://rpol.net/") == "/"


def test_find_game_dir_by_gi_prefix_and_reuse(tmp_path):
    raw = tmp_path / "raw"
    assert store.find_game_dir(raw, "5") is None
    d = store.create_game_dir(raw, "5", "First Name!")
    assert d.name == "5-first-name"
    # a later, different name must not create a second folder
    assert store.find_game_dir(raw, "5") == d
    assert store.find_game_dir(raw, "50") is None  # prefix is gi + "-", not a bare prefix
    assert store.create_game_dir(raw, "7", "").name == "7"


def test_manifest_last_line_wins(tmp_path):
    st = store.Store(tmp_path)
    t = make_task("public-list", "https://rpol.net/game.php?gi=1", page=1)
    st.record(t, 500, "t1")
    st.record(t, 200, "t2", relpath="a.html", body=b"x")
    assert st.latest()[t.key]["status"] == 200
    assert len(st.entries()) == 2


def test_truncated_manifest_line_ignored_and_next_append_is_clean(tmp_path):
    st = store.Store(tmp_path)
    t = make_task("public-list", "https://rpol.net/game.php?gi=1", page=1)
    st.record(t, 200, "t1", relpath="a.html", body=b"x")
    with open(st.manifest_path, "a") as f:
        f.write('{"key": "/broken", "sta')  # torn write, no newline
    assert len(st.entries()) == 1
    st.record(t, 200, "t3", relpath="a.html", body=b"x")
    assert [e["fetched"] for e in st.entries()] == ["t1", "t3"]
    for line in st.manifest_path.read_text().splitlines()[:1]:
        json.loads(line)


def test_atomic_write_leaves_no_temp_and_keeps_old_version(tmp_path):
    st = store.Store(tmp_path)
    st.save_file("lists/p.html", b"one", "S1")
    st.save_file("lists/p.html", b"one", "S2")  # same content: no extra file
    assert sorted(p.name for p in (tmp_path / "lists").iterdir()) == ["p.html"]
    st.save_file("lists/p.html", b"two", "S3")
    names = sorted(p.name for p in (tmp_path / "lists").iterdir())
    assert names == ["p.html", "p@S3.html"] and not any(n.endswith(".tmp") for n in names)
    assert (tmp_path / "lists/p.html").read_bytes() == b"two"
    assert (tmp_path / "lists/p@S3.html").read_bytes() == b"one"


def test_entry_with_a_deleted_file_counts_as_pending_not_a_crash(tmp_path):
    from rpol_scrape import plan
    from rpol_scrape.tasks import make_task
    st = store.Store(tmp_path)
    t = make_task("cast", "https://x/gameinfo.php?action=cast&gi=1")
    st.record(t, 200, "2026-01-01T00:00:00+00:00", relpath="pages/cast.html", body=b"<html></html>")
    assert plan.is_done(st.latest()[t.key]) and st.missing_files() == []
    (tmp_path / "pages/cast.html").unlink()
    e = st.latest()[t.key]
    assert not plan.is_done(e) and plan.is_pending(t, e) and st.missing_files() == [t.key]
