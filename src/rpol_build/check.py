"""Render checks. The plugin renders RUBB to HTML; the site rendered the original. Both are reduced to the same
canonical token list and compared, so a converted post is only accepted when it looks the same, and a source
can be tested against the page it came from (the pair catalogue)."""
import re
import tempfile
from html.parser import HTMLParser
from pathlib import Path

from . import convert, wiki

_WRAP = re.compile(r'^\s*(?:<p>\s*)*<div class="rubb-post">\n?(.*)</div>\s*(?:</p>\s*)*$', re.S)


class _Tokens(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.t = []

    def _tag(self, tag, attrs):
        d = {}
        for k, v in attrs:
            v = v or ""
            if k == "class":
                v = " ".join(sorted(v.split()))
            elif k == "style":
                v = re.sub(r"\s+", "", v).rstrip(";")
            d[k] = v
        self.t.append(("<" + tag, tuple(sorted(d.items()))))

    def handle_starttag(self, tag, attrs):
        self._tag(tag, attrs)

    handle_startendtag = handle_starttag

    def handle_endtag(self, tag):
        if tag not in ("br", "hr", "img"):
            self.t.append(("</" + tag, ()))

    def handle_data(self, data):
        if self.t and self.t[-1][0] == "<br" and data.startswith("\n"):
            data = data[1:]  # the newline written after a <br> is layout only (the site is not consistent about it)
            if not data:
                return
        if self.t and self.t[-1][0] == "#":
            self.t[-1] = ("#", self.t[-1][1] + data)
        else:
            self.t.append(("#", data))


def tokens(html: str) -> list:
    p = _Tokens()
    p.feed(html)
    p.close()
    return p.t


def plugin_inner(rendered: str) -> str:
    """The post part of the plugin's output (its `rubb-post` wrapper and the final `<br>` removed)."""
    m = _WRAP.match(rendered)
    return m.group(1) if m else rendered


def site_inner(html: str) -> str:
    """The site's body without its edit note."""
    root = convert.parse(html)
    convert._drop_edit_note(root)
    return _serialise(root.kids)


def _serialise(kids) -> str:
    out = []
    for k in kids:
        if k.tag is None:
            out.append(k.text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
        else:
            a = "".join(f' {n}="{v.replace(chr(34), "&quot;").replace("&", "&amp;")}"' for n, v in k.attrs.items())
            out.append(f"<{k.tag}{a}>" + ("" if k.tag in convert._VOID else _serialise(k.kids) + f"</{k.tag}>"))
    return "".join(out)


def _strip_end(tok: list) -> list:
    """Both sides end with one `<br>` (and a newline): not part of the comparison."""
    tok = list(tok)
    if tok and tok[-1][0] == "#" and not tok[-1][1].strip():
        tok.pop()
    if tok and tok[-1][0] == "<br":
        tok.pop()
    if tok and tok[-1][0] == "#" and not tok[-1][1].strip():
        tok.pop()
    return tok


def compare(site_html: str, plugin_html: str) -> str | None:
    """None when they match, else a short description of the first difference."""
    a = _strip_end(tokens(site_inner(site_html)))
    b = _strip_end(tokens(plugin_inner(plugin_html)))
    for i, (x, y) in enumerate(zip(a, b)):
        if x != y:
            return f"at token {i}: site {x!r:.80} / plugin {y!r:.80}"
    if len(a) != len(b):
        return f"length: site {len(a)} tokens, plugin {len(b)}"
    return None


def render_rubb(texts: dict, base: Path | None = None) -> dict:
    """{key: plugin HTML} for {key: RUBB text}: one tiddlywiki run with the base wiki's plugin."""
    keys = list(texts)
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        work = tmp / "w"
        items = [{"title": f"rc/{i}", "type": "text/x-rubb", "tags": "rpol-batch", "text": texts[k]} for i, k in enumerate(keys)]
        wiki.write_folder(work, items, "check", [])
        got = wiki.render_batch(work, [f"rc/{i}" for i in range(len(keys))], tmp)
    return {k: got[f"rc/{i}"] for i, k in enumerate(keys)}


def check_conversions(posts: dict) -> dict:
    """{key: html} -> {key: {"status": "converted"|"fallback", "rubb"?, "reasons": [...], "lossy": bool}}."""
    res, cand = {}, {}
    for k, html in posts.items():
        try:
            text, info = convert.to_rubb(html)
        except convert.Unsupported as e:
            res[k] = {"status": "fallback", "reasons": [f"unsupported: {e}"]}
            continue
        cand[k] = (text, info)
    rendered = render_rubb({k: v[0] for k, v in cand.items()}) if cand else {}
    for k, (text, info) in cand.items():
        diff = compare(posts[k], rendered[k])
        if diff:
            res[k] = {"status": "fallback", "reasons": [f"render differs {diff}"]}
        else:
            res[k] = {"status": "converted", "rubb": text, "reasons": [], "lossy": info["lossy"],
                      "edit_note": info["edit_note"], "constructs": info["constructs"]}
    return res


CONVERSIONS = "conversions.jsonl"


def convert_all(bdir: Path, only_threads=None, only_scope=None, log=print) -> dict:
    """Convert and check every post that has no source. Writes conversions.jsonl (one line per post) and returns
    the counts. Reads only the B1 records."""
    from . import records
    posts, meta = {}, {}
    for f in sorted((bdir / "posts").rglob("*.jsonl")):
        for r in records.read_jsonl(f):
            if r["body_type"] != "html":
                continue
            if only_scope and r["scope"] != only_scope or only_threads and r["ti"] not in only_threads:
                continue
            k = (r["scope"], r["ti"], r["pos"])
            posts[k], meta[k] = r["body"], r["msg"]
    log(f"checking {len(posts)} posts that have no RUBB source")
    res = check_conversions(posts)
    rows = [{"scope": k[0], "ti": k[1], "pos": k[2], "msg": meta[k], **v}
            for k, v in sorted(res.items(), key=lambda kv: (kv[0][0], int(kv[0][1]), kv[0][2]))]
    path = bdir / CONVERSIONS
    if not (only_threads or only_scope):
        records.write_jsonl(path, rows)
    from collections import Counter
    counts = Counter(r["status"] for r in rows)
    why = Counter()
    for r in rows:
        for x in r["reasons"]:
            why[re.sub(r"at token \d+: ", "at token N: ", x)[:90] if x.startswith("render") else x] += 1
    return {"posts": len(rows), "converted": counts["converted"], "fallback": counts["fallback"],
            "lossy": sum(1 for r in rows if r.get("lossy")), "reasons": why.most_common(), "written": not (only_threads or only_scope)}


# ---- pair catalogue: the source against the page it came from ----

_CONSTRUCT = re.compile(r"<\s*/?\s*([a-zA-Z][a-zA-Z0-9]*)|\[\s*/?\s*(roll|private|secret|language|list|code|pre|img|url|b|i|u|s|"
                        r"sup|sub|tt|spoiler|hidden|quote|blockquote|table|\*)\b", re.I)
_VIEWER = re.compile(r"\[\s*(private|secret|language)\b|<\s*(spoiler|hidden)\b|\[\s*(spoiler|hidden)\b", re.I)


def constructs_in(source: str) -> list:
    names = set()
    for m in _CONSTRUCT.finditer(source):
        n = (m.group(1) or m.group(2)).lower()
        if m.group(2):
            n = "[" + n
        names.add(n)
    for m in _VIEWER.finditer(source):
        names.add("[" + next(g for g in m.groups() if g).lower() + " (viewer-dependent)")
    return sorted(names)


def _visible(html: str) -> str:
    return re.sub(r"\s+", " ", "".join(t[1] for t in tokens(html) if t[0] == "#")).strip()


def catalogue(pairs: dict) -> dict:
    """{key: (source RUBB, site HTML)} -> the catalogue. Each source is rendered by the plugin and compared with
    the page it came from, so this lists what the plugin and the site agree on, and what differs, per construct."""
    rendered = render_rubb({k: v[0] for k, v in pairs.items()})
    posts = {"match": 0, "differ": 0}
    per, samples, notes = {}, {}, {"source has text the page does not show": 0, "page has text the source lacks": 0}
    for k, (src, html) in pairs.items():
        diff = compare(html, rendered[k])
        names = constructs_in(src) or ["(plain text)"]
        status = "differ" if diff else "match"
        posts[status] += 1
        if diff:
            a, b = _visible(site_inner(html)), _visible(plugin_inner(rendered[k]))
            if len(b) > len(a):
                notes["source has text the page does not show"] += 1
            elif len(a) > len(b):
                notes["page has text the source lacks"] += 1
        for n in names:
            c = per.setdefault(n, {"posts": 0, "match": 0, "differ": 0})
            c["posts"] += 1
            c[status] += 1
            if diff and len(samples.setdefault(n, [])) < 3:
                samples[n].append({"key": list(k), "diff": diff})
    return {"posts": posts, "constructs": dict(sorted(per.items(), key=lambda kv: -kv[1]["posts"])),
            "samples": samples, "notes": notes}


def catalogue_all(cfg, st, bdir: Path, only_threads=None, only_scope=None, log=print) -> dict:
    from . import records
    src = {}
    for f in sorted((bdir / "posts").rglob("*.jsonl")):
        for r in records.read_jsonl(f):
            if r["body_type"] == "rubb" and not r["rolls"]:
                src[(r["scope"], r["ti"], r["pos"])] = r["body"]
    pairs = {}
    for scope, ti, pos, _msg, html in records.rendered_bodies(cfg, st, only_scope, only_threads):
        if (scope, ti, pos) in src:
            pairs[(scope, ti, pos)] = (src[(scope, ti, pos)], html)
    log(f"pairing {len(pairs)} posts that have both a RUBB source and the site's page")
    out = catalogue(pairs)
    if not (only_threads or only_scope):
        import json
        (bdir / "pair-catalogue.json").write_text(json.dumps(out, ensure_ascii=False, indent=1, sort_keys=True),
                                                  encoding="utf8")
    return out
