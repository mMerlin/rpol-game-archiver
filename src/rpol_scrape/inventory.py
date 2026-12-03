"""Thread inventory: derived from the saved list pages, never stored separately."""
import re
from dataclasses import asdict, dataclass, field
from urllib.parse import parse_qs, urljoin, urlparse

from bs4 import BeautifulSoup

from .discover import page_bar

_WS = re.compile(r"\s+")
_PUBLIC = re.compile(
    r"For group (?P<group>\S+)\s+by (?P<starter>.+?)\s+with (?P<replies>\d+) repl(?:y|ies)\.?"
    r"(?:\s*Last reply:\s*(?P<last>.+?)\s+by (?P<by>.+?))?\s*(?:Posted:\s*(?P<posted>.+?))?\s*$")
_PRIVATE = re.compile(  # the "To:" part is split off first; the time has no "Last reply:" label here
    r"(?:private thread\s+)?by (?P<starter>.+?)\s+with (?P<replies>\d+) repl(?:y|ies)\.?"
    r"(?:\s*(?:Last reply:\s*)?(?P<last>.+?)\s+by (?P<by>.+?))?\s*$")


@dataclass
class Thread:
    scope: str  # "public" or "private"
    ti: str
    title: str
    date: str = ""  # the opaque date value from the link (not an identity)
    ci: str = ""  # viewer character id (private links only)
    group: str = ""
    starter: str = ""
    replies: int | None = None
    last_reply: str = ""
    last_by: str = ""
    posted: str = ""  # shown instead of "Last reply" when there are no replies
    to: str = ""
    notice: bool = False
    closed: bool = False
    has_first_link: bool = False
    details: str = ""  # the row's details text, kept whole so nothing is lost
    page: int = 1
    url: str = ""

    def as_dict(self):
        return asdict(self)


def _row_text(el) -> str:
    return _WS.sub(" ", el.get_text(" ")).strip()


def parse_rows(body: bytes, url: str, scope: str, page: int = 1) -> list[Thread]:
    """Thread rows of one saved list page, in page order. Rows without a thread link are ignored."""
    soup = BeautifulSoup(body, "lxml")
    out = []
    for li in soup.select("li.odd, li.even"):
        a = li.select_one(".threadtitle a[href*='display.cgi']")
        if not a:
            continue
        q = parse_qs(urlparse(urljoin(url, a["href"])).query)
        notice = a.select_one("span.notice") is not None
        title = _row_text(a)
        if notice:
            title = re.sub(r"^Notice:\s*", "", title)
        flag = li.select_one(".threadflag")
        flags = flag.get("class", []) if flag else []
        # The private list leaves <li> tags unclosed, so rows nest: use only each row's own elements,
        # which are always the first match in document order.
        details_el = li.select_one(".threaddetails")
        main = (details_el.select_one("div.w-100") or details_el) if details_el else None
        to = ""
        if main is not None:
            to_el = main.select_one(".overflow-ellipsis")
            if to_el is not None:
                to = re.sub(r"^To:\s*", "", _row_text(to_el))
                to_el.extract()
        details = _row_text(main) if main is not None else ""
        m = (_PUBLIC if scope == "public" else _PRIVATE).search(details)
        g = m.groupdict() if m else {}
        if scope == "private" and g.get("replies") == "0":  # no replies: the time is the first post
            g["posted"], g["last"] = g.get("last"), ""
        links = li.select_one(".threadinfo .threadlinks")
        out.append(Thread(
            scope=scope, ti=(q.get("ti") or [""])[0], title=title,
            date=(q.get("date") or [""])[0], ci=(q.get("ci") or [""])[0],
            group=g.get("group") or "", starter=g.get("starter") or "",
            replies=int(g["replies"]) if g.get("replies") else None,
            last_reply=g.get("last") or "", last_by=g.get("by") or "",
            posted=g.get("posted") or "", to=to or g.get("to") or "",
            notice=notice, closed="closed" in flags,
            has_first_link=bool(links) and any(x.get_text(strip=True) == "first" for x in links.select("a")),
            details=details, page=page, url=url))
    return out


def build(stores: dict) -> tuple[list[Thread], dict]:
    """All threads from the saved list pages, plus per-scope checks.

    The checks dict reports, per scope, the pages saved and the page count each page's bar claimed.
    """
    threads, checks = [], {}
    st = stores.get("game")
    if not st:
        return threads, checks
    entries = [e for e in st.latest().values() if e.get("status") == 200 and e.get("file")
               and e["kind"] in ("public-list", "private-list")]
    entries.sort(key=lambda e: (e["kind"], e.get("ids", {}).get("page", 1)))
    for e in entries:
        scope = e["kind"].split("-")[0]
        page = e.get("ids", {}).get("page", 1)
        body = st.read_file(e["file"])
        threads += parse_rows(body, e["url"], scope, page)
        c = checks.setdefault(scope, {"pages": [], "expected": None})
        c["pages"].append(page)
        bar = page_bar(body)
        if bar:
            c["expected"] = max(c["expected"] or 0, bar[1])
    return threads, checks


def problems(threads: list[Thread], checks: dict) -> list[str]:
    """Things worth a look at the manual check: missing pages, duplicate ids, unparsed rows."""
    out = []
    for scope, c in checks.items():
        if c["expected"] and sorted(c["pages"]) != list(range(1, c["expected"] + 1)):
            out.append(f"{scope}: pages saved {sorted(c['pages'])}, the page bar says {c['expected']}")
    seen = {}
    for t in threads:
        k = (t.scope, t.ti)
        if k in seen:
            out.append(f"{t.scope} thread {t.ti} appears on pages {seen[k]} and {t.page}")
        seen[k] = t.page
        if t.replies is None:
            out.append(f"{t.scope} thread {t.ti}: row details not understood: {t.details[:60]!r}")
    return out
