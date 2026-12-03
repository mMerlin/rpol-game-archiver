"""Records -> TiddlyWiki tiddlers (plain dicts, in the JSON form the `tiddlywiki` CLI loads).

Per post, three tiddlers (sequenced view, tested for TiddlyWiki 5.3.8 with the RUBB plugin):
  <base>        wikitext wrapper, tagged `post`: a <details> whose summary names the post and whose body is the
                meta tiddler, then the body tiddler transcluded. Carries the fields that filters use.
  <base>/meta   the left column of the site (author, role, post count, tagline, time, edited, flags).
  <base>/body   the post itself. Its `type` selects the renderer: text/x-rubb for a RUBB source; for the
                site's rendered HTML (until B3 converts it) wikitext limited to html tags, see inline_html().
                No title prefix is needed.
The wrapper must be a wikitext (or untyped) tiddler: wrappers of type x-rubb, plain or html show the
transclusion markup literally (tested in tests/test_wiki.py).

Titles: <gi>/<ti>/<msg> public, <gi>/priv/<ti>/<msg> private (private message numbers restart in each thread);
a message number used more than once in a thread gets `~<position>` so each copy has its own title.
A thread is <gi>/<ti> (<gi>/priv/<ti>), a character <gi>/char/<ci>. Indexes are filters, never stored lists."""
import html as html_mod
import re
from pathlib import Path

from . import images as images_mod, records, site
from .site import Raw

BODY_TYPES = {"rubb": "text/x-rubb", "html": "text/vnd.tiddlywiki"}  # html: inline wikitext, see inline_html()
_ROLL_TOKEN = re.compile(r"\[roll=([^\]:\s]+)\]")


def prefix(gi: str, scope: str) -> str:
    return f"{gi}/priv" if scope == "private" else gi


def thread_title(gi, scope, ti) -> str:
    return f"{prefix(gi, scope)}/{ti}"


def character_title(gi, ci) -> str:
    return f"{gi}/char/{ci}"


def post_title(gi, scope, ti, msg, pos=None) -> str:
    return f"{prefix(gi, scope)}/{ti}/{msg}" + (f"~{pos}" if pos is not None else "")


def with_roll_details(body: str, rolls: list) -> str:
    """`[roll=<id>]` -> `[roll=<id>:<hover text>]` with `]` escaped, as the plugin reads it (design 5b)."""
    tips = {r["id"]: r["tip"] for r in rolls if r.get("tip")}

    def one(m):
        tip = tips.get(m.group(1))
        return m.group(0) if tip is None else f"[roll={m.group(1)}:{tip.replace(']', '&#93;')}]"
    return _ROLL_TOKEN.sub(one, body)


def _fields(**kw) -> dict:
    """Tiddler fields are strings; empty and missing values are left out."""
    return {k: str(v) for k, v in kw.items() if v is not None and v != "" and v != []}


def _view(field: str) -> str:
    return f'<$view field="{field}"/>'


def _meta_text(r: dict, bios: list, char_title: str, portrait: str = "") -> str:
    who = _view("author")
    if char_title:
        who = f'<$link to="{char_title}">{who}</$link>'
    lines = [f"<strong>{who}</strong>"]
    count = f", {_view('posts-count')} posts" if r.get("posts_count") is not None else ""
    if r.get("_role"):
        lines.append(f"{_view('sidebar-role')}{count}")
    elif count:
        lines.append(count[2:])
    lines += [_view(f"bio-{i}") for i in range(1, len(bios) + 1)]
    if r.get("posted"):
        lines.append(_view("posted"))
    if r.get("edited"):
        lines.append(f"edited: {_view('edited')}")
    if r.get("flags"):
        lines.append(f"flags: {_view('flags')}" + (f" (missing before: {_view('gap')})" if r.get("gap") else ""))
    return portrait + "<br>\n".join(lines) + ('<div style="clear:both"></div>' if portrait else "")


def post_tiddlers(gi: str, r: dict, repeated: set, chars: dict, conv: dict | None = None, links=None) -> list:
    """The wrapper, meta and body tiddlers of one post record. `conv` is this post's entry in conversions.jsonl
    (a post with no RUBB source): converted ones become RUBB, the others stay the site's HTML."""
    r = dict(r)
    note = None
    if r["body_type"] == "html" and conv is not None:
        if conv["status"] == "converted":
            r.update(body=conv["rubb"], body_type="rubb", body_source="converted")
        else:
            r["body_source"] = "html-fallback"
            note = conv["reasons"][0][:200] if conv["reasons"] else None
    scope, ti, msg = r["scope"], r["ti"], r["msg"]
    base = post_title(gi, scope, ti, msg, r["pos"] if msg in repeated else None)
    ch = chars.get(r["ci"] or r["author"], {})
    role = r.get("sidebar_role", ch.get("sidebar_role"))
    bios = r.get("sidebar_bio", ch.get("sidebar_bio")) or []
    portrait = r.get("sidebar_portrait", ch.get("sidebar_portrait")) or ""
    char_title = character_title(gi, r["ci"]) if r["ci"] else (f"{gi}/char/name/{r['author']}" if ch else "")
    common = dict(game=gi, scope=scope, thread=ti, msg=msg, pos=r["pos"])
    meta_fields = _fields(**common, author=r["author"], ci=r["ci"], **{"posts-count": r["posts_count"]},
                          **{"sidebar-role": role}, portrait=portrait, posted=r["posted"], edited=r["edited"],
                          flags=" ".join(r["flags"]), gap=" ".join(str(g) for g in r["gap"]))
    meta_fields.update({f"bio-{i}": b for i, b in enumerate(bios, 1)})
    meta_fields["rpol-part"] = "meta"
    meta = {"title": f"{base}/meta", "type": "text/vnd.tiddlywiki", **meta_fields,
            "text": _meta_text({**r, "_role": role}, bios, char_title, portrait_html(links, portrait))}
    btype = BODY_TYPES[r["body_type"]]
    text = with_roll_details(r["body"], r["rolls"]) if r["body_type"] == "rubb" else inline_html(r["body"], links)
    body = {"title": f"{base}/body", "type": btype,
            **_fields(**common, **{"body-source": r["body_source"], "rpol-part": "body"}),
            "text": text}
    lossy = bool(conv and conv.get("lossy") and r["body_source"] == "converted")
    wrapper = {"title": base, "tags": f"post {scope}" + (" lossy" if lossy else ""),
               **_fields(**common, author=r["author"], ci=r["ci"], subject=r["subject"], posted=r["posted"],
                         edited=r["edited"], flags=" ".join(r["flags"]), gap=" ".join(str(g) for g in r["gap"]),
                         **{"posts-count": r["posts_count"], "body-source": r["body_source"],
                            "thread-title": r["thread_title"], "source-subject": r.get("source_subject"),
                            "rolls": len(r["rolls"]), "convert-note": note, "lossy": "yes" if lossy else "",
                            "character": char_title, "in-thread": thread_title(gi, scope, ti),
                            "when": records.posted_activity(r["posted"]), "rpol-part": "post"}),
               # the message number links to the body: the post's RUBB, the part most often wanted on its own
               "text": (f'<details><summary>[[msg #{msg}|{base}/body]] · {_view("author")} · {_view("subject")}</summary>'
                        f"{{{{{base}/meta}}}}</details>\n\n{{{{{base}/body}}}}")}
    return [wrapper, meta, body]


def thread_tiddler(gi: str, t: dict) -> dict:
    scope, ti = t["scope"], t["ti"]
    assert str(ti).isdigit(), ti  # the thread id goes into a filter
    flt = f"[tag[post]field:scope[{scope}]field:thread[{ti}]nsort[pos]]"
    notice = bool(t.get("notice"))
    act = re.sub(r"\D", "", t.get("activity") or "").ljust(12, "0")
    return {"title": thread_title(gi, scope, ti), "tags": f"thread {scope}" + (" notice" if notice else ""),
            **_fields(game=gi, scope=scope, thread=ti, **{"thread-title": t["title"]}, starter=t.get("starter"),
                      **{"display-title": ("Notice: " if notice else "") + t["title"]},
                      notice="yes" if notice else "", activity=t.get("activity"),
                      order=act + str(ti).zfill(8),  # sorts by last activity, then thread number
                      replies=t.get("replies"), closed="yes" if t.get("closed") else "", group=t.get("group"),
                      to=t.get("to")),
            "text": f'!! <$view field="display-title"/>\n\n<$list filter="{flt}">\n\n<$transclude mode="block"/>\n\n</$list>'}


def in_list_order(made: list, scope: str) -> list:
    """The thread tiddlers of one scope in the start page's order, like the site: notices first, then the newest
    activity first."""
    return sorted((t for t in made if t["scope"] == scope), key=lambda t: (t.get("notice") == "yes", t["order"]),
                  reverse=True)


def _esc(text: str) -> str:
    return html_mod.escape(str(text), quote=False)


# The tiddlers the build writes itself are plain wikitext (the default type). Text that comes from the site (a
# game, character or page name) is written as is only when wikitext would show it unchanged; otherwise it goes in
# a $text widget, which shows it literally (no formatting, CamelCase links, dashes, transclusions, ...).
_PLAIN = re.compile(r"[\w .,:;()&'?!+=%#/-]*")
_MARKUP = re.compile(r"''|//|__|--|,,|&\w+;|&#|\b[A-Z][a-z]+[A-Z]|^[!*#;:>|]|https?:")


def _text(s) -> str:
    s = str(s)
    if _PLAIN.fullmatch(s) and not _MARKUP.search(s):
        return s
    assert '"""' not in s, s
    return f'<$text text="""{s}"""/>'


def _link(text, to: str) -> str:
    """`[[text|to]]`, TiddlyWiki's own link, when the text and title allow it; else a $link widget."""
    text = str(text)
    assert "|" not in to and "]]" not in to and '"' not in to, to
    if "|" not in text and "]" not in text and "[" not in text and "\n" not in text and text.strip() == text and text:
        return f"[[{text}|{to}]]"
    return f'<$link to="{to}">{_text(text)}</$link>'


def portrait_html(links, url: str, cls: str = "rpol-portrait") -> str:
    """An <img> for a portrait: from its image tiddler when embedded, else from its original address."""
    if not url:
        return ""
    if links is None:
        return f'<img class="{cls}" alt="" src="{url}"/>'
    _tag, attrs = links.rewrite("img", [("class", cls), ("alt", ""), ("src", url)])
    return "<img" + _Inline._attrs(attrs) + "/>"


def character_key_title(gi: str, c: dict) -> str:
    return f"{gi}/char/{c['ci'] or 'name/' + c['name']}"


def character_tiddler(gi: str, c: dict, links=None, info: dict | None = None, desc_title: str = "",
                      thread_posts: list | None = None, name_titles: dict | None = None,
                      portrait_in_desc: bool = False) -> dict:
    """One character: what the cast, the posts and the character pages say, its portrait, its description (from
    its own tiddler) and the threads it posted in. `thread_posts` is [(thread tiddler title, posts)]. The portrait
    is shown in the header only when the description does not already show it (`portrait_in_desc`)."""
    ci = c.get("ci") or ""
    info = info or {}
    portrait = info.get("portrait") or c.get("sidebar_portrait") or ""
    fields = _fields(game=gi, ci=ci, name=c["name"], status=c.get("status"), role=c.get("role"),
                     **{"other-names": " ".join(f"[[{n}]]" for n in c.get("other_names", []))},
                     posts=c.get("posts"), **{"sidebar-role": c.get("sidebar_role"),
                                                "sidebar-varies": " ".join(c.get("sidebar_varies", []))},
                     tag=info.get("Tag"), groups=info.get("Groups"), **{"last-post": info.get("Last Post")},
                     portrait=portrait, description=desc_title)
    bios = c.get("sidebar_bio") or []
    fields.update({f"bio-{i}": b for i, b in enumerate(bios, 1)})
    lines = [f"!! {_view('name')}"]
    head = [f"{label}: {_view(f)}" for label, f in (
        ("role", "role"), ("tag", "tag"), ("status", "status"), ("posts", "posts"), ("groups", "groups"),
        ("last post", "last-post")) if f in fields]
    others = c.get("other_names") or []
    if others:
        nt = name_titles or {}
        head.append("also posted as: " + ", ".join(
            _link(n, nt[n]) if n in nt else _text(n) for n in others))
    head += [_view(f"bio-{i}") for i in range(1, len(bios) + 1)]
    if c.get("status") == "no-character-id":
        head.append("Posts under this name carry no character id (the name is not a character in the cast).")
    # the portrait floats beside the details, which are one line each (a hard line break block)
    text = ("\n".join(lines) + "\n\n" + ("" if portrait_in_desc else portrait_html(links, portrait))
            + '"""\n' + "\n".join(head) + '\n"""')
    if desc_title:
        text += f"\n\n!!! Description\n\n{{{{{desc_title}}}}}"
    if thread_posts:
        text += "\n\n!!! Threads\n\n" + "\n".join(
            f'* <$link to="{t}"><$view tiddler="{t}" field="display-title"/></$link>: {n} post(s)'
            for t, n in thread_posts)
    return {"title": character_key_title(gi, c), "tags": "character", **fields,
            "text": text + '\n\n<div style="clear:both"></div>'}


def cast_tiddler(gi: str, chars: list) -> dict:
    """An index of the characters in this wiki, as on the site's cast page plus deleted and unnamed ones."""
    groups = (("current", "In the cast"), ("deleted", "Deleted characters"),
              ("no-character-id", "Names on posts with no character id"))
    out = ["!! Characters"]
    for status, label in groups:
        rows = sorted((c for c in chars if c.get("status") == status), key=lambda c: (-(c.get("posts") or 0), c["name"]))
        if not rows:
            continue
        out.append(f"\n!!! {label}\n\n|!Name |!Role |!Posts |")
        for c in rows:
            role = c.get("role") or c.get("sidebar_role") or ""
            out.append(f'|{_link(c["name"], character_key_title(gi, c))} |{_text(role) if role else ""} | {c.get("posts") or ""}|')
    return {"title": f"{gi}/cast", "tags": "rpol-index", "game": gi, "text": "\n".join(out)}


RECIPIENTS_TITLE = "$:/config/philduby/rubb/PrivateToRecipients"
RECIPIENTS_FIXED = ("GM",)


def recipients_tiddler(chars: list) -> dict | None:
    """The RUBB plugin's list of names for its "Private to" button, one per line: the fixed GM entry the site's
    "Insert a private line" list starts with, then every character in the cast, sorted as the site sorts them.
    (The site's own list also has "Multiple Recipients", which the plugin does not need, and leaves out the
    account's own character.) None when the cast page was not saved: the plugin's default stays."""
    names = sorted({c["name"] for c in chars if c.get("status") == "current" and c.get("name")} - set(RECIPIENTS_FIXED),
                   key=lambda n: (n.casefold(), n))
    if not names:
        return None
    return {"title": RECIPIENTS_TITLE, "text": "\n".join((*RECIPIENTS_FIXED, *names)) + "\n"}


PAGE_CAPTIONS = {"game-info": "Game information", "cast": "The cast (the site's page)", "map": "Game map",
                 "scratchpad": "ScratchPad", "my-character": "Character details (own character)", "rolls": "Die rolls",
                 "dice-roller": "Dice log"}


def page_title(gi: str, row: dict) -> str:
    ids = row.get("ids") or {}
    extra = ids.get("gamemap") if row["kind"] == "map" else ids.get("ci") if row["kind"] == "rolls" else None
    return f"{gi}/page/{row['kind']}" + (f"/{extra}" if extra else "")


def page_tiddler(gi: str, row: dict, html: str, links=None, caption: str = "") -> dict:
    kind = row["kind"]
    caption = caption or PAGE_CAPTIONS.get(kind, kind)
    body = inline_html(site.page_html(kind, html), links)[len(HTML_RULES):]
    own = kind in site.OWN_KINDS
    extra = {}
    if kind == "dice-roller":
        _h, n, secret = site.dice_log(html)
        extra = {"entries": n, "secret-left-out": secret}
        note = f"{n} roll(s), newest first, as the site's log showed them when saved"
        if secret:
            note += (f"; {secret} secret roll(s) by the account that saved the page are left out here (they are on its "
                     "own die rolls page, tagged private)")
        body = f"<p>{_esc(note)}.</p>" + body
    return {"title": page_title(gi, row), "tags": "page" + (" private" if own else ""), "type": "text/vnd.tiddlywiki",
            **_fields(game=gi, **{"page-kind": kind, "source-url": row["url"], "raw-file": row["file"],
                                  "caption": caption}, scope="private" if own else "", **extra),
            "text": HTML_RULES + f"<h2>{_esc(caption)}</h2>" + body}


def description_tiddler(gi: str, c: dict, html: str, links=None) -> dict:
    return {"title": f"{character_key_title(gi, c)}/description", "tags": "character-description",
            "type": "text/vnd.tiddlywiki", **_fields(game=gi, ci=c["ci"], **{"raw-file": c.get("desc_file")}),
            "text": inline_html(site.page_html("character-desc", html), links)}


def load_conversions(bdir: Path) -> dict:
    """{(scope, ti, pos): entry} from conversions.jsonl, if `convert` has been run."""
    return {(c["scope"], c["ti"], c["pos"]): c for c in records.read_jsonl(bdir / "conversions.jsonl")}


def build_tiddlers(bdir: Path, gi: str, select: list, use_conversions: bool = True, raw_dir: Path | None = None,
                   base_url: str = "https://rpol.net", images=None, pages: bool = False,
                   private_pages: bool = True) -> tuple[list, dict]:
    """Tiddlers for the chosen threads, `select` being [(scope, ti)], from the records in `bdir`; with `pages`
    (a whole-game build) also every character and the supporting pages. `raw_dir` is the game's raw folder (the
    character and supporting pages are read from it); `images` an images.ImageBox, or None for no embedding."""
    threads = {(t["scope"], t["ti"]): t for t in records.read_jsonl(bdir / "threads.jsonl")}
    chars = {}
    for c in records.read_jsonl(bdir / "characters.jsonl"):
        chars[c["ci"] or c["name"]] = c
    conv = load_conversions(bdir) if use_conversions else {}
    # first the records and every title, so links between them can be resolved
    loaded, titles = [], set()
    for scope, ti in select:
        files = sorted((bdir / "posts" / scope).glob(f"{ti}-*.jsonl"))
        recs = [r for f in files for r in records.read_jsonl(f)]
        seen, repeated = set(), set()
        for r in recs:
            (repeated if r["msg"] in seen else seen).add(r["msg"])
        loaded.append((threads[(scope, ti)], recs, repeated))
        titles.add(thread_title(gi, scope, ti))
        titles.update(post_title(gi, scope, ti, r["msg"], r["pos"] if r["msg"] in repeated else None) for r in recs)
    per_author = {}
    for t, recs, _ in loaded:
        for r in recs:
            key = r["ci"] or r["author"]
            per_author.setdefault(key, {}).setdefault(thread_title(gi, t["scope"], t["ti"]), 0)
            per_author[key][thread_title(gi, t["scope"], t["ti"])] += 1
    keep = list(chars.values())
    char_titles = {c["ci"]: character_key_title(gi, c) for c in keep if c["ci"]}
    name_titles = {c["name"]: character_key_title(gi, c) for c in keep if not c["ci"]}
    links = site.Links(gi, base_url, titles, char_titles, images, post_title, thread_title)

    out, counts = [], {"threads": 0, "posts": 0, "html_bodies": 0, "converted": 0, "private_posts": 0,
                       "private_threads": 0, "by_source": {}}
    made_threads = []
    for t, recs, repeated in loaded:
        scope, ti = t["scope"], t["ti"]
        out.append(thread_tiddler(gi, t))
        made_threads.append(out[-1])
        wrappers = []
        for r in recs:
            c = conv.get((scope, ti, r["pos"])) if r["body_type"] == "html" else None
            made = post_tiddlers(gi, r, repeated, chars, c, links)
            out += made
            wrappers.append(made[0])
            counts["posts"] += 1
            counts["converted"] += made[2]["body-source"] == "converted"
            counts["html_bodies"] += made[2]["type"] == BODY_TYPES["html"]
            counts["private_posts"] += scope == "private"
            src = made[2]["body-source"]
            counts["by_source"][src] = counts["by_source"].get(src, 0) + 1
        wrappers.sort(key=lambda w: int(w["pos"]))  # the thread's order (its page lists posts by pos)
        for a, b in zip(wrappers, wrappers[1:]):
            a["next"], b["prev"] = b["title"], a["title"]
        counts["threads"] += 1
        counts["private_threads"] += scope == "private"

    for scope in ("public", "private"):  # each list on the start page in its order
        rows = in_list_order(made_threads, scope)
        for a, b in zip(rows, rows[1:]):
            a["next"], b["prev"] = b["title"], a["title"]

    def raw(rel):
        return (raw_dir / rel).read_text(encoding="utf8", errors="replace") if raw_dir and rel and (raw_dir / rel).exists() else None
    order = {thread_title(gi, t["scope"], t["ti"]): (t["scope"] != "public", t.get("activity") or "") for t, _, _ in loaded}
    counts.update(characters=0, descriptions=0, pages=0, private_pages=0, pages_skipped=[])
    for c in keep:
        info_html, desc_html = raw(c.get("info_file")), raw(c.get("desc_file"))
        desc_title, in_desc = "", False
        if desc_html is not None:
            d = description_tiddler(gi, c, desc_html, links)
            out.append(d)
            desc_title = d["title"]
            in_desc = 'class="portrait"' in d["text"]  # the site's description page shows it beside the text
            counts["descriptions"] += 1
        tp = sorted(per_author.get(c["ci"] or c["name"], {}).items(), key=lambda kv: order[kv[0]][1], reverse=True)
        tp.sort(key=lambda kv: order[kv[0]][0])  # public first, each newest first
        out.append(character_tiddler(gi, c, links, site.info_fields(info_html) if info_html else None,
                                     desc_title, tp, name_titles, in_desc))
        counts["characters"] += 1
    out.append(cast_tiddler(gi, keep))
    page_list, counts["recipients"] = [], 0
    if pages:
        rcp = recipients_tiddler(keep)
        if rcp is not None:
            out.append(rcp)
            counts["recipients"] = rcp["text"].count("\n") - len(RECIPIENTS_FIXED)
        names = {c["ci"]: c["name"] for c in chars.values() if c["ci"]}
        for row in records.read_jsonl(bdir / "pages.jsonl"):
            kind = row["kind"]
            if kind in ("character-desc", "character-info"):
                continue
            html = raw(row["file"])
            if kind in site.SKIP_KINDS or html is None or (kind in site.OWN_KINDS and not private_pages):
                counts["pages_skipped"].append(row["file"])
                continue
            ids = row.get("ids") or {}
            caption = (f"Game map: {ids['title']}" if kind == "map" and ids.get("title") not in (None, "", "main")
                       else f"Die rolls: {names.get(ids.get('ci'), ids.get('ci'))}" if kind == "rolls" else "")
            p = page_tiddler(gi, row, html, links, caption)
            out.append(p)
            page_list.append((p["title"], p["caption"], kind in site.OWN_KINDS))
            counts["pages"] += 1
            counts["private_pages"] += kind in site.OWN_KINDS
    counts["page_list"] = page_list
    return out, counts


# ---- the site's HTML as inline wikitext ----
# A `text/html` tiddler is always shown in a fixed-size <iframe>, which is useless inside a thread list. A
# wikitext tiddler limited to the `html` and `entity` rules (the rule set the RUBB plugin itself uses for its
# output) shows the same markup inline, with the wiki's styles. Everything else in the text stays literal.
from html.parser import HTMLParser

_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
_ATTR_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_:.-]*$")
HTML_RULES = "\\rules only html entity commentinline commentblock\n"


# wikitext reads the content of a tag as separate paragraphs when the tag is directly followed by a blank line
# (so `<pre>` + blank lines would lose them); an empty comment between the two stops that.
_BLANK_AFTER_TAG = re.compile(r"[^\S\n\r]*\r?\n[^\S\n\r]*\r?\n")


class _Inline(HTMLParser):
    """Re-emits HTML as wikitext's own html syntax: attribute values decoded and re-quoted (wikitext does not
    decode entities in attributes), void tags self-closed, stray end tags dropped, open tags closed at the end."""

    def __init__(self, rewrite=None):
        super().__init__(convert_charrefs=False)
        self.out, self.stack, self.just_opened = [], [], False  # stack: (source tag, emitted tag or None)
        self.rewrite = rewrite  # (tag, attrs) -> (tag to emit or None, attrs); see site.Links.rewrite

    @staticmethod
    def _attrs(attrs) -> str:
        parts = []
        for name, value in attrs:
            if not _ATTR_NAME.match(name):
                continue
            if value is None:
                parts.append(name)
            elif isinstance(value, Raw):
                parts.append(f"{name}={value}")
            elif '"' not in value:
                parts.append(f'{name}="{value}"')
            elif "'" not in value:
                parts.append(f"{name}='{value}'")
            else:
                parts.append(f'{name}="""{value.replace(chr(34) * 3, chr(34))}"""')
        return "".join(" " + p for p in parts)

    def _open(self, tag, attrs, void):
        emit, attrs = self.rewrite(tag, attrs) if self.rewrite else (tag, attrs)
        if emit:
            self.out.append(f"<{emit}{self._attrs(attrs)}{'/' if void else ''}>")
        return emit

    def handle_starttag(self, tag, attrs):
        void = tag in _VOID
        emit = self._open(tag, attrs, void)
        if not void:
            self.stack.append((tag, emit))
        self.just_opened = not void and bool(emit)

    def handle_startendtag(self, tag, attrs):
        self.just_opened = False
        self._open(tag, attrs, True)

    def handle_endtag(self, tag):
        self.just_opened = False
        if tag in _VOID or tag not in (src for src, _ in self.stack):
            return
        while self.stack:
            src, emit = self.stack.pop()
            if emit:
                self.out.append(f"</{emit}>")
            if src == tag:
                break

    def handle_data(self, data):
        if self.just_opened and _BLANK_AFTER_TAG.match(data):
            self.out.append("<!---->")
        self.just_opened = False
        self.out.append(data)

    def handle_entityref(self, name):
        self.just_opened = False
        self.out.append(f"&{name};")

    def handle_charref(self, name):
        self.just_opened = False
        self.out.append(f"&#{name};")

    def handle_comment(self, data):
        pass  # a comment is not part of what the site showed

    def handle_decl(self, decl):
        pass

    def unknown_decl(self, data):
        pass

    def handle_pi(self, data):
        pass


def inline_html(html: str, links=None) -> str:
    """Wikitext that shows `html` inline: `<div class="rpol">` around the re-emitted markup. With `links` (a
    site.Links), links and images are pointed at the wiki (see site.py)."""
    p = _Inline(links.rewrite if links is not None else None)
    p.just_opened = True  # directly after the wrapper's own opening tag
    p.feed(html)
    p.close()
    p.out += [f"</{emit}>" for _, emit in reversed(p.stack) if emit]
    return HTML_RULES + '<div class="rpol">' + "".join(p.out) + "</div>"


def start_tiddler(gi: str, game_name: str, select: list, threads, partial: bool, page_list=()) -> dict:
    """The page the wiki opens on: the game, what the file holds, a reminder about private threads, thread lists.
    `threads` are the thread records; the chosen ones are listed, like the site: notices first, then the newest
    activity first."""
    n_priv = sum(1 for sc, _ in select if sc == "private")
    lines = [f"! {_text(game_name)}",
             f"RPoL game {gi}: {len(select) - n_priv} public and {n_priv} private thread(s)"
             + (" (a partial archive: only the threads chosen when it was built)" if partial else "") + "."]
    if n_priv:
        lines.append("''This wiki holds private threads.'' They are tagged `private`; check them before sharing the file.")
    own = [p for p in page_list if p[2]]
    if own:
        lines.append("It also holds pages only the account that saved them could see (ScratchPad, character "
                     "details, die rolls), tagged `private`.")
    items = [f"* {_link('Characters', f'{gi}/cast')}",
             f"* {_link('Posts by character', f'{gi}/views')} (and saved filters)"]
    items += [f"* {_link(cap, t)}{' (private)' if mine else ''}" for t, cap, mine in page_list]
    lines.append("!! Game\n\n" + "\n".join(items))
    chosen = set(select)
    made = [thread_tiddler(gi, t) for t in threads if (t["scope"], t["ti"]) in chosen]
    for scope, label in (("public", "Public threads"), ("private", "Private threads")):
        rows = in_list_order(made, scope)
        if rows:
            lines.append(f"!! {label}\n\n" + "\n".join(
                f"* {_link(t['display-title'], t['title'])}"
                + (f" ({t['replies']} repl{'y' if str(t['replies']) == '1' else 'ies'})" if t.get("replies") not in (None, "") else "") for t in rows))
    return {"title": f"{gi}/start", "tags": "start", "caption": game_name, "text": "\n\n".join(lines)}


# ---- views and saved filters (B5) ----

FILTERS = (  # (slug, description, filter): shown in Advanced Search > Filter, in the drop-down list
    ("private", "RPoL: private posts, threads and pages", "[tag[private]]"),
    ("private-posts", "RPoL: private posts", "[tag[post]tag[private]]"),
    ("public-posts", "RPoL: public posts", "[tag[post]tag[public]]"),
    ("html-fallback", "RPoL: posts kept as the site's HTML", "[tag[post]field:body-source[html-fallback]]"),
    ("converted", "RPoL: posts converted from the site's HTML", "[tag[post]field:body-source[converted]]"),
    ("rolls", "RPoL: posts with dice rolls", "[tag[post]!field:rolls[0]]"),
    ("flags", "RPoL: posts with flags (repeats, gaps, source checks)", "[tag[post]has[flags]]"),
    ("edited", "RPoL: edited posts", "[tag[post]has[edited]]"),
    ("notices", "RPoL: notice threads", "[tag[thread]tag[notice]]"),
    ("characters", "RPoL: characters by posts", "[tag[character]!nsort[posts]]"),
    ("deleted", "RPoL: deleted characters", "[tag[character]field:status[deleted]]"),
    ("pages", "RPoL: supporting pages", "[tag[page]]"),
)


NAV_TITLE = "$:/rpol/templates/nav"
# A view template: TiddlyWiki shows it on every tiddler open in the story river (not on tiddlers included in
# another, such as the posts on a thread page). It shows nothing except on the three parts of a post (field
# `rpol-part`), where it adds the thread, the posts before and after (from the post's `prev` and `next`, keeping
# to the same part) and the post's other parts. The body's own text is left as it is. On a thread it adds the
# game's start page (up) and the threads before and after it in that list (the thread's `prev` and `next`).
NAV_TEXT = """\\procedure rpol-nav-link(to, label, tip)
<%if [<to>is[blank]] %><span class="rpol-nav-off"><<label>></span><%elseif [<to>match<currentTiddler>] %><span class="rpol-nav-here" title=<<tip>>><<label>></span><%else%><$link to=<<to>> tooltip=<<tip>>><<label>></$link><%endif%>
\\end
<%if [<currentTiddler>has[rpol-part]] %>
<$let post={{{ [<currentTiddler>field:rpol-part[post]] ~[<currentTiddler>split[/]butlast[]join[/]] }}}
      sfx={{{ [<currentTiddler>get[rpol-part]!match[post]addprefix[/]] }}}
      thread={{{ [<post>get[in-thread]] }}}
      prev={{{ [<post>get[prev]addsuffix<sfx>] }}}
      next={{{ [<post>get[next]addsuffix<sfx>] }}}>
<div class="rpol-nav"><$link to=<<thread>>><$view tiddler=<<thread>> field="display-title"/></$link> · <$transclude $variable="rpol-nav-link" to=<<prev>> label="◀" tip="previous post"/> msg #<$view tiddler=<<post>> field="msg"/> <$transclude $variable="rpol-nav-link" to=<<next>> label="▶" tip="next post"/> · <$transclude $variable="rpol-nav-link" to=<<post>> label="🔗 post" tip="the whole post"/> · <$transclude $variable="rpol-nav-link" to={{{ [<post>addsuffix[/meta]] }}} label="ⓘ info" tip="the author box"/> · <$transclude $variable="rpol-nav-link" to={{{ [<post>addsuffix[/body]] }}} label="📄 text" tip="the post's RUBB"/></div>
</$let>
<%elseif [<currentTiddler>tag[thread]has[game]] %>
<$let up={{{ [<currentTiddler>get[game]addsuffix[/start]] }}}
      prev={{{ [<currentTiddler>get[prev]] }}}
      next={{{ [<currentTiddler>get[next]] }}}>
<div class="rpol-nav"><$link to=<<up>> tooltip="the game's start page">⤴ <$view tiddler=<<up>> field="caption"/></$link> · <$transclude $variable="rpol-nav-link" to=<<prev>> label="◀" tip={{{ [<prev>get[display-title]] }}}/> <$view field="scope"/> thread <$transclude $variable="rpol-nav-link" to=<<next>> label="▶" tip={{{ [<next>get[display-title]] }}}/></div>
</$let>
<%endif%>
"""


def nav_template() -> dict:
    return {"title": NAV_TITLE, "tags": "$:/tags/ViewTemplate", "list-before": "$:/core/ui/ViewTemplate/body",
            "text": NAV_TEXT}


def filter_tiddlers() -> list:
    return [{"title": f"$:/rpol/filters/{slug}", "tags": "$:/tags/Filter", "filter": flt, "description": desc,
             "text": ""} for slug, desc, flt in FILTERS]


def views_tiddler(gi: str) -> dict:
    """One character's posts by date, in all threads or one: chosen from lists, shown as links or as posts."""
    st = f"$:/state/rpol/{gi}/view"
    text = f"""\\procedure rpol-posts(filter)
<$let n={{{{{{ [subfilter<filter>count[]] }}}}}}>

<<n>> post(s), oldest first<%if [<n>compare:number:gt[200]] [{{{st}/mode}}match[full]] +[count[]match[2]] %> (showing the first 200)<%endif%>.

<%if [{{{st}/mode}}match[full]] %>
<$list filter="[subfilter<filter>limit[200]]"><$transclude mode="block"/></$list>
<%else%>
<ol>
<$list filter="[subfilter<filter>]"><li><$link><$view field="thread-title"/>, msg #<$view field="msg"/></$link> (<$view field="posted"/>)</li></$list>
</ol>
<%endif%>

</$let>
\\end

!! Posts by character

Character: <$select tiddler="{st}/character" default="">
<option value="">(choose a character)</option>
<$list filter="[tag[character]field:game[{gi}]!nsort[posts]]"><option value=<<currentTiddler>>><$view field="name"/> (<$view field="posts"/>)</option></$list>
</$select>
Thread: <$select tiddler="{st}/thread" default="">
<option value="">(all threads)</option>
<$list filter="[tag[thread]field:game[{gi}]tag[public]!sort[order]] [tag[thread]field:game[{gi}]tag[private]!sort[order]]"><option value=<<currentTiddler>>><$view field="display-title"/><%if [all[current]tag[private]] %> (private)<%endif%></option></$list>
</$select>
Show: <$radio tiddler="{st}/mode" value="list" default="list"> links</$radio> <$radio tiddler="{st}/mode" value="full" default="list"> posts</$radio>

<$let char={{{{{st}/character}}}} thr={{{{{st}/thread}}}}>

<%if [<char>is[blank]] %>

Choose a character.

<%elseif [<thr>is[blank]] %>
<$transclude $variable="rpol-posts" $mode="block" filter="[tag[post]field:character<char>sort[when]]"/>
<%else%>
<$transclude $variable="rpol-posts" $mode="block" filter="[tag[post]field:character<char>field:in-thread<thr>sort[when]]"/>
<%endif%>
</$let>

!!! Filters

The same lists as filters, for Advanced Search (Filter tab), where the drop-down also has ready-made filters starting "RPoL:":

* one character by date: `[tag[post]field:character[{gi}/char/<ci>]sort[when]]`
* that character within one thread: add `field:in-thread[{gi}/<ti>]` (a private thread is `{gi}/priv/<ti>`)
* a thread in order: `[tag[post]field:in-thread[{gi}/<ti>]nsort[pos]]`
* everything private (posts, threads and own-account pages): `[tag[private]]`
"""
    return {"title": f"{gi}/views", "tags": "rpol-index", "game": gi, "text": text}
