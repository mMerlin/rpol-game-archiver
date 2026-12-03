"""Survey of the posts that have no RUBB source: which HTML constructs they use, how many times and in how many
posts. It decides what the converter must understand (converted in order of frequency)."""
import json
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

from . import convert, records


class _Census(HTMLParser):
    def __init__(self, c: dict):
        super().__init__(convert_charrefs=False)
        self.c, self.seen = c, set()

    def _count(self, kind, name):
        self.c[kind][name] += 1
        self.seen.add((kind, name))

    def handle_starttag(self, tag, attrs):
        self._count("tag", tag)
        for n, v in attrs:
            self._count("attribute", f"{tag}[{n}]")
            if n == "class":
                self._count("class", f"{tag}.{'.'.join((v or '').split())}")
            if n == "style":
                self._count("style", f"{tag}: {(v or '').strip()}")

    handle_startendtag = handle_starttag

    def handle_entityref(self, name):
        self._count("entity", "&" + name + ";")

    def handle_charref(self, name):
        self._count("entity", "&#" + name + ";")


def survey(bdir: Path) -> dict:
    counts = {k: Counter() for k in ("tag", "class", "attribute", "style", "entity")}
    in_posts = {k: Counter() for k in counts}
    n = 0
    for f in sorted((bdir / "posts").rglob("*.jsonl")):
        for r in records.read_jsonl(f):
            if r["body_type"] != "html":
                continue
            n += 1
            p = _Census(counts)
            p.feed(r["body"])
            p.close()
            for kind, name in p.seen:
                in_posts[kind][name] += 1
    return {"posts": n, **{k: [{"name": name, "uses": c, "posts": in_posts[k][name]} for name, c in counts[k].most_common()]
                           for k in counts}}


def write(bdir: Path, data: dict) -> Path:
    path = bdir / "survey.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf8")
    return path


def lines(data: dict, top: int = 12) -> list:
    out = [f"{data['posts']} posts have no RUBB source (their body is the site's HTML)"]
    for kind, label in (("tag", "tags"), ("class", "classes"), ("attribute", "attributes"), ("style", "styles"),
                        ("entity", "entities")):
        rows = data[kind]
        out.append(f"{label} ({len(rows)} different): " + ", ".join(f"{r['name']} {r['uses']}/{r['posts']}" for r in rows[:top])
                   + (" ..." if len(rows) > top else ""))
    out.append("(each is uses/posts)")
    return out
