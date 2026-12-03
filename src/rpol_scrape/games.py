"""Game list from the account home page, and choosing a game by id or name."""
import html
import re
from dataclasses import dataclass
from pathlib import Path

from .store import Store

_ANCHOR = re.compile(r"<a\b([^>]*)>(.*?)</a>", re.I | re.S)
_HREF = re.compile(r"""href\s*=\s*["']?[^"'>\s]*game\.php\?gi=(\d+)""", re.I)
_TITLE = re.compile(r"""title\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.I)
_TAGS = re.compile(r"<[^>]+>")


@dataclass
class Game:
    gi: str
    name: str
    deleted: bool = False
    note: str = ""  # the home page's hover text (last posted and so on)


def parse_games(body: bytes) -> list[Game]:
    """Every game the home page links to, once each, in page order. Links with no text are skipped."""
    seen, out = set(), []
    for m in _ANCHOR.finditer(body.decode("utf8", "replace")):
        attrs, inner = m.groups()
        h = _HREF.search(attrs)
        name = re.sub(r"\s+", " ", html.unescape(_TAGS.sub("", inner))).strip()
        if not h or not name or h.group(1) in seen:
            continue
        t = _TITLE.search(attrs)
        note = html.unescape((t.group(1) or t.group(2)) if t else "").strip()
        seen.add(h.group(1))
        out.append(Game(h.group(1), name, "Deleted Game" in note, note))
    return out


def saved_home(raw_root: Path) -> bytes | None:
    """The newest saved account home page, found through the manifest."""
    st = Store(raw_root / "_account")
    entry = st.latest().get("/")
    if entry and entry.get("status") == 200 and entry.get("file"):
        return st.read_file(entry["file"])
    return None


def find(query: str, games: list[Game]) -> list[Game]:
    """Exact id, else exact name, else all names containing the query (case-insensitive)."""
    q = query.strip().casefold()
    by_id = [g for g in games if g.gi == q]
    if by_id:
        return by_id
    exact = [g for g in games if g.name.casefold() == q]
    if exact:
        return exact
    return [g for g in games if q in g.name.casefold()]


def describe(g: Game) -> str:
    return f"{g.gi:>6s}  {g.name}" + ("  (deleted)" if g.deleted else "")
