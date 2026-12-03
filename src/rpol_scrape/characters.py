"""Characters seen in saved thread pages, set against the cast page. Derived, never stored.

The cast page lists the characters that exist now. A character that was deleted still appears
on its old posts, with its name as plain text and a portrait link that carries the id, so the
thread pages are the only place its name survives."""
import html
import re
from collections import Counter
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlparse

from . import discover, plan

_DETAILS = re.compile(rb"<div class=.messagedetails.>(.*?)<div class=.authoringdetails.>", re.S)
_AUTHOR = re.compile(rb"<span class=.messageauthor[^>]*>(.*?)</span>", re.S)
_CI = re.compile(rb"[?&;]ci=(\d+)")


def scan_page(body: bytes) -> list:
    """(ci or "", author name) for every message on a saved thread page (regular expressions:
    fast on pages of a megabyte or more)."""
    out = []
    for m in _DETAILS.finditer(body):
        chunk = m.group(1)
        a = _AUTHOR.search(chunk)
        name = html.unescape(re.sub(rb"<[^>]+>", b"", a.group(1)).decode("utf8", "replace")).strip() if a else ""
        ci = _CI.search(chunk)
        out.append((ci.group(1).decode() if ci else "", re.sub(r"\s+", " ", name)))
    return out


@dataclass
class Character:
    ci: str
    names: Counter = field(default_factory=Counter)
    posts: int = 0
    threads: set = field(default_factory=set)
    in_cast: bool | None = None  # None when the cast page has not been saved
    cast_name: str = ""  # the name on the cast page (authoritative for a current character)
    role: str = ""  # from the cast page, for example "player" or "NPC"

    @property
    def name(self) -> str:
        return self.cast_name or (self.names.most_common(1)[0][0] if self.names else "")

    @property
    def status(self) -> str:
        return "unknown" if self.in_cast is None else ("current" if self.in_cast else "deleted")

    def as_dict(self):
        return {"ci": self.ci, "name": self.name, "other_names": [n for n in self.names if n != self.name], "role": self.role,
                "status": self.status, "posts": self.posts, "threads": len(self.threads)}


def cast_rows(store, cfg) -> dict | None:
    """{ci: cast row} from the saved cast page, or None when it has not been saved."""
    for e in store.latest().values():
        if e["kind"] == "cast" and plan.is_done(e) and e.get("file"):
            return {r["ci"]: r for r in discover.cast_rows(store.read_file(e["file"]))}
    return None


def build(store, cfg) -> tuple[list, Counter]:
    """(characters sorted by posts, names on posts that carry no character id, with their counts)."""
    chars, anonymous = {}, Counter()
    for e in store.latest().values():
        ids = e.get("ids", {})
        if e["kind"] != "thread-page" or not plan.is_done(e) or not e.get("file") \
                or (e.get("note") or "").startswith("unusable"):
            continue
        for ci, name in scan_page(store.read_file(e["file"])):
            if not ci:
                anonymous[name or "(blank)"] += 1
                continue
            c = chars.setdefault(ci, Character(ci))
            c.posts += 1
            c.threads.add((ids.get("scope"), ids.get("ti")))
            if name:
                c.names[name] += 1
    cast = cast_rows(store, cfg)
    for ci in (cast or ()):
        chars.setdefault(ci, Character(ci))
    for c in chars.values():
        c.in_cast = None if cast is None else c.ci in cast
        if cast and c.ci in cast:
            c.cast_name, c.role = cast[c.ci]["name"], cast[c.ci]["role"]
    return sorted(chars.values(), key=lambda c: (-c.posts, c.ci)), anonymous
