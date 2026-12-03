"""Pure discovery: saved HTML in, follow-up tasks out. Later milestones register more kinds."""
import html
import re
from typing import Callable
from urllib.parse import parse_qs, urldefrag, urljoin, urlparse

from bs4 import BeautifulSoup

from . import safety
from .tasks import make_task

REGISTRY: dict[str, Callable] = {}  # kind -> fn(html: bytes, url: str, cfg) -> list[Task]


def register(kind: str):
    def deco(fn):
        REGISTRY[kind] = fn
        return fn
    return deco


EXTRA: dict[str, list] = {}  # kind -> further discoverers (supporting pages found on any page)


def register_extra(kind: str):
    def deco(fn):
        EXTRA.setdefault(kind, []).append(fn)
        return fn
    return deco


def discover(kind: str, body: bytes, url: str, cfg) -> list:
    fn = REGISTRY.get(kind)
    out = list(fn(body, url, cfg)) if fn else []
    for extra in EXTRA.get(kind, []):
        out += extra(body, url, cfg)
    return out


_TITLE = re.compile(rb"<title[^>]*>(.*?)</title>", re.I | re.S)
_PREFIX = re.compile(r"^\s*(?:role\s*play\s*on\s*line!?|rpol)\s*[:\-|]?\s*", re.I)


def parse_game_name(body: bytes) -> str | None:
    """Best-effort game name from the page <title>. The exact markup is unverified (STOP 1)."""
    m = _TITLE.search(body)
    if not m:
        return None
    t = html.unescape(m.group(1).decode("utf8", "replace")).strip()
    t = _PREFIX.sub("", t).strip()
    return t or None


def _soup(body: bytes) -> BeautifulSoup:
    return BeautifulSoup(body, "lxml")


def _links(soup, url: str, selector: str) -> list[str]:
    """Absolute, fragment-free URLs of the links matching selector, in page order, no repeats."""
    seen, out = set(), []
    for a in soup.select(selector):
        href = a.get("href")
        if not href:
            continue
        full = urldefrag(urljoin(url, href))[0]
        if full not in seen:
            seen.add(full)
            out.append(full)
    return out


def _page_number(url: str, param_hint: str = "page") -> int:
    """The page number from the first query parameter whose name contains the hint, else 1."""
    for k, v in parse_qs(urlparse(url).query, keep_blank_values=True).items():
        if param_hint in k and v and v[0].isdigit():
            return int(v[0])
    return 1


def page_bar(body: bytes) -> tuple[int, int] | None:
    """(current, total) from the "Page: X of Y" line, if the page has one."""
    m = re.search(r"Page:\s*(\d+)\s*of\s*(\d+)", _soup(body).get_text(" "))
    return (int(m.group(1)), int(m.group(2))) if m else None


@register("public-list")
def public_list(body: bytes, url: str, cfg) -> list:
    soup = _soup(body)
    out = []
    for u in _links(soup, url, ".gamepagenav a[href*='threadpage=']"):
        page = _page_number(u, "threadpage")
        if page > 1:  # page 1 is always a seed; a threadpage=1 link must not become a second key
            out.append(make_task("public-list", u, page=page))
    for u in _links(soup, url, "#threadfilter a[href*='filter']"):
        out.append(make_task("group-filter", u))
    return out


@register("private-list")
def private_list(body: bytes, url: str, cfg) -> list:
    """Further pages, if the private list has any. The paging markup is unverified until fetched."""
    soup = _soup(body)
    out = []
    for u in _links(soup, url, ".gamepagenav a[href*='private.cgi']"):
        out.append(make_task("private-list", u, page=_page_number(u)))
    return out


@register("thread-page")
def thread_page(body: bytes, url: str, cfg) -> list:
    """The other pages of a thread fetched page by page. A whole-thread page has none to follow."""
    q = parse_qs(urlparse(url).query, keep_blank_values=True)
    if "all" in q.get("show", []):
        return []
    ti, priv = (q.get("ti") or [""])[0], (q.get("priv") or [""])[0]
    out = []
    for u in _links(_soup(body), url, "a[href*='msgpage=']"):
        lq = parse_qs(urlparse(u).query, keep_blank_values=True)
        page = (lq.get("msgpage") or [""])[0]
        if (lq.get("ti") or [""])[0] != ti or (lq.get("priv") or [""])[0] != priv:
            continue
        if "show" in lq or not page.isdigit():  # the "[all]" link and bare msgpage= links
            continue
        out.append(make_task("thread-page", u, ti=ti, scope="private" if priv else "public",
                             page=int(page), mode="paged"))
    return out


# ---- supporting pages (M5): cast, characters, maps, rolls ----
# Their markup is unverified, so these read link addresses only (regular expressions on the
# raw bytes, which is also fast on large thread pages). Each task URL is rebuilt in one
# canonical form so the same page found from different places is one key.

SUPPORT_KINDS = ("game-info", "cast", "character-desc", "character-info", "my-character",
                 "dice-roller", "rolls", "map", "scratchpad")
IMAGE_KINDS = ("image",)

_A = re.compile(rb"<a\s([^>]*)>(.*?)</a>", re.I | re.S)
_ATTR = re.compile(r"""(href|title)\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.I)
GENERIC = {"description", "desc", "info", "information", "details", "pm", "rmail", "quote", "reply",
           "view", "edit", "profile", "character", "character details", "more", "link", ""}
_TITLE_FOR = re.compile(r"\bfor\s+(.+)$", re.I)


def _hrefs(body: bytes):
    """(query dict, path, label) for each same-site link, entities unescaped.

    The label is the best name the link offers: its text, unless that is a generic word such as
    "Description" or "Info", in which case the name after "for" in its title text
    ("View the character description for Casey"), else empty."""
    for m in _A.finditer(body):
        attrs = {k.lower(): html.unescape(a or b) for k, a, b in _ATTR.findall(m.group(1).decode("utf8", "replace"))}
        href = attrs.get("href")
        if not href:
            continue
        text = re.sub(r"<[^>]+>", "", html.unescape(m.group(2).decode("utf8", "replace"))).strip()
        if text.lower() in GENERIC:
            t = _TITLE_FOR.search(attrs.get("title", ""))
            text = t.group(1).strip() if t else ""
        u = urlparse(href)
        if u.netloc or safety.forbidden(href):  # other sites, and delete/download/logout/markread links
            continue
        yield parse_qs(u.query, keep_blank_values=True), u.path, text


def _gi(cfg, q) -> str:
    return (q.get("gi") or [cfg.game])[0]


def cast_rows(body: bytes) -> list:
    """One dict per cast row: ci, name, role, posts, last. The name is a link for most characters and
    plain text for others (such as NPCs without a description), so the row's first cell is read."""
    soup = _soup(body)
    out = []
    for row in soup.select("div.hovershow"):
        m = re.search(r"[?&;]ci=(\d+)", str(row))
        cell = row.select_one("div.tr > div.td")
        if not m or cell is None:
            continue
        first = cell.find(string=True, recursive=False)
        link = cell.find("a")
        name = (link.get_text(strip=True) if link is not None else (first or "").strip())
        cells = [c.get_text(" ", strip=True) for c in row.select("div.tr > div.td")]
        out.append({"ci": m.group(1), "name": name, "posts": cells[1] if len(cells) > 1 else "",
                    "role": cells[2] if len(cells) > 2 else "", "last": cells[3] if len(cells) > 3 else ""})
    return out


@register("cast")
def cast(body: bytes, url: str, cfg) -> list:
    """The cast page is the authority on which characters exist: each one gets a description page
    and an information page. Characters seen only in thread posts (deleted ones) are not fetched."""
    if cfg is None or not cfg.game:
        return []
    base = cfg.base_url.rstrip("/")
    out = []
    for r in cast_rows(body):
        for kind, u in (("character-desc", f"{base}/gameinfo.php?action=viewdescription&gi={cfg.game}&ci={r['ci']}"),
                        ("character-info", f"{base}/gameinfo.php?gi={cfg.game}&ci={r['ci']}")):
            out.append(make_task(kind, u, ci=r["ci"], title=r["name"]))
    return out


@register("game-info")
def game_info(body: bytes, url: str, cfg) -> list:
    """The map page and the cast page, from their links. The main map has no `gamemap` parameter."""
    if cfg is None or not cfg.game:
        return []
    base = cfg.base_url.rstrip("/")
    seen, out = set(), []
    for q, path, text in _hrefs(body):
        action = (q.get("action") or [""])[0]
        if not path.endswith("gameinfo.php") or _gi(cfg, q) != cfg.game:
            continue
        if action == "viewmap" and "map" not in seen:
            seen.add("map")
            out.append(make_task("map", f"{base}/gameinfo.php?action=viewmap&gi={cfg.game}",
                                 gamemap="main", title="main"))
        if action == "cast" and "cast" not in seen:
            seen.add("cast")
            out.append(make_task("cast", f"{base}/gameinfo.php?action=cast&gi={cfg.game}"))
    return out


_OPTION = re.compile(r"<option\s+value=['\"]?([^'\">\s]*)['\"]?[^>]*>(.*?)</option>", re.I | re.S)


@register("map")
def map_page(body: bytes, url: str, cfg) -> list:
    """Other maps, from the drop-down of the map page (one per option except "main"). The drop-down
    is a POST form on the site; the same page is requested with a plain GET parameter instead. A game
    with no map has an empty drop-down, so nothing is found."""
    if cfg is None or not cfg.game:
        return []
    base = cfg.base_url.rstrip("/")
    out, seen = [], set()
    sel = re.search(r"<select[^>]*name=['\"]gamemap['\"][^>]*>(.*?)</select>", body.decode("utf8", "replace"), re.I | re.S)
    for m in _OPTION.finditer(sel.group(1) if sel else ""):
        v, label = m.group(1).strip(), re.sub(r"<[^>]+>", "", html.unescape(m.group(2))).strip()
        if v and v != "main" and v not in seen:
            seen.add(v)
            out.append(make_task("map", f"{base}/gameinfo.php?action=viewmap&gi={cfg.game}&gamemap={v}",
                                 gamemap=v, title=label))
    return out


@register("my-character")
def my_character(body: bytes, url: str, cfg) -> list:
    """Rolls pages linked from your character details (the link carries a timestamp)."""
    if cfg is None or not cfg.game:
        return []
    return rolls_from_posts(body, url, cfg)


_ROLLS = re.compile(rb"""href=["']([^"']*profile\.cgi\?[^"']*action=rolls[^"']*)["']""", re.I)


@register_extra("thread-page")
def rolls_from_posts(body: bytes, url: str, cfg) -> list:
    """The "rolls" link on your own posts. Every post's link shows the same page (only the
    timestamp differs), so one task per character is enough; the timestamp is not part of the key."""
    if cfg is None or not cfg.game or b"action=rolls" not in body:
        return []
    base = cfg.base_url.rstrip("/")
    seen, out = set(), []
    for m in _ROLLS.finditer(body):
        q = parse_qs(urlparse(html.unescape(m.group(1).decode("utf8", "replace"))).query)
        ci = (q.get("ci") or [""])[0]
        if ci.isdigit() and ci not in seen and _gi(cfg, q) == cfg.game:
            seen.add(ci)
            ts = (q.get("timestamp") or [""])[0]
            out.append(make_task("rolls", f"{base}/usermodules/profile.cgi?action=rolls&gi={cfg.game}"
                                 f"&ci={ci}&timestamp={ts}", ci=ci, timestamp=ts, title=""))
    return out


# ---- images (M5): every http(s) image a saved page refers to, except site furniture ----

_IMG = re.compile(rb"""<img\s[^>]*?\bsrc\s*=\s*(?:"([^"]+)"|'([^']+)')""", re.I)


def image_urls(body: bytes, page_url: str, base: str) -> list:
    """Absolute addresses of the images on a page, in page order, no repeats. Relative addresses are
    resolved against the page. Site furniture (same-site /images/ and the like) is left out."""
    seen, out = set(), []
    for m in _IMG.finditer(body):
        src = html.unescape((m.group(1) or m.group(2)).decode("utf8", "replace")).strip()
        u = urldefrag(urljoin(page_url, src))[0]
        if u not in seen and urlparse(u).scheme in ("http", "https") and not safety.is_furniture(u, base):
            seen.add(u)
            out.append(u)
    return out


def image_tasks(body: bytes, page_url: str, cfg) -> list:
    """Image tasks for a saved page. The key is the whole address: the same path on two hosts is two images."""
    from .tasks import Task
    return [Task("image", u, u, {}) for u in image_urls(body, page_url, cfg.base_url)
            if safety.is_allowed_image(u, cfg.base_url)]
