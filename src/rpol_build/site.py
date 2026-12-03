"""The site's own pages and links, made fit for the wiki (no requests; reads saved files only).

- `page_html(kind, html)`: the content of a saved supporting page (game information, cast, map, character
  description, scratchpad, ...) with the site furniture taken out: menus, header and footer, scripts, and form
  controls (a textarea's text is kept, as preformatted text).
- `Links`: decides where a link or image address in saved HTML points in the wiki. A link to a character
  description becomes a link to the character tiddler, a link to a message or thread in the wiki to that post or
  thread, an action link (rMail, private message, profile, die roller, ...) is dropped and its text kept, and
  anything else becomes an absolute address on the site. An image that is embedded gets its data from the image
  tiddler; any other image keeps its original address.
"""
import re
from urllib.parse import parse_qs, urljoin, urlparse

from bs4 import BeautifulSoup

# Pages that are tools on the site, not content: nothing to archive. (The die roller page is kept for its dice
# log, without the roller form; see dice_log().)
SKIP_KINDS = ("group-filter",)
# Pages only the account that saved them can see: tagged `private` like private threads.
OWN_KINDS = ("scratchpad", "my-character", "rolls")
_ACTION = re.compile(r"/(rmail\.cgi|message\.cgi|private\.cgi|login\.cgi|usermodules/|admin/|help/|chat\.cgi|stickylist)")
_CONTROLS = ("input", "select", "option", "button", "label", "script", "style", "noscript", "link", "meta")


def _content(soup):
    """The page's main section, or its body (pop-up pages have no section)."""
    sec = soup.find("section", class_="content") or soup.body or soup
    for a in sec.find_all("a", id=("top", "bottom")):
        a.decompose()
    for t in sec.find_all(_CONTROLS):
        t.decompose()
    for t in sec.find_all("textarea"):
        pre = soup.new_tag("pre", attrs={"class": "usergenerated"})
        pre.string = t.get_text()
        t.replace_with(pre)
    for t in sec.find_all("form"):
        t.unwrap()
    return sec


def dice_log(html: str) -> tuple[str, int, int]:
    """The public dice log from the die roller page: (HTML, entries kept, secret rolls left out). The roller form
    above it and the "Refresh the dice log" links are dropped. A "Secret Roll" is in the log only because the
    account that saved the page made it; it is also on that account's own (private) rolls page, so it is left out."""
    soup = BeautifulSoup(html, "html.parser")
    sec = soup.find("section") or soup.body or soup
    refresh = [a for a in sec.find_all("a") if a.get_text(strip=True) == "Refresh the dice log"]
    if not refresh:
        return "", 0, 0
    start = refresh[0].find_parent("div", class_="info_box")
    kept, secret = [], 0
    for box in start.find_next_siblings("div", class_="info_box") if start is not None else []:
        if any(a.get_text(strip=True) == "Refresh the dice log" for a in box.find_all("a")):
            break
        for entry in box.find_all("p"):
            if any("Secret Roll" in t.get_text() for t in entry.find_all(class_="red")):
                secret += 1
                entry.decompose()
        kept.append(box)
    n = sum(len(b.find_all("p")) for b in kept)
    return "".join(str(b) for b in kept), n, secret


def page_html(kind: str, html: str) -> str:
    if kind == "dice-roller":
        return dice_log(html)[0]
    soup = BeautifulSoup(html, "html.parser")
    sec = _content(soup)
    if kind == "cast":
        for t in sec.find_all(class_="hidden"):  # the hover rows: send links and repeated counts
            t.decompose()
    elif kind == "character-desc":
        body = sec.find(class_="info_table")
        if body is not None:
            sec = body
    elif kind == "scratchpad":
        keep = [t for t in (sec.find("h3"), sec.find("pre")) if t is not None]
        saved = re.search(r"Last saved [^.<]*\.", sec.get_text())
        return "".join(str(t) for t in keep) + (f"<p>{saved.group(0)}</p>" if saved else "")
    elif kind == "rolls":
        for t in sec.find_all(["header", "footer", "nav"]):
            t.decompose()
    return sec.decode_contents().strip()


def info_fields(html: str) -> dict:
    """{label: value} from the table on a character information page (Tag, Groups, Last Post, # Posts), and
    the portrait address as `portrait`."""
    soup = BeautifulSoup(html, "html.parser")
    sec = _content(soup)
    out = {}
    for tr in sec.find_all(class_="tr"):
        tds = tr.find_all(class_="td", recursive=False)
        if len(tds) == 2:
            out[" ".join(tds[0].get_text().split())] = " ".join(tds[1].get_text().split())
    img = sec.find("img", class_="portrait")
    if img is not None and img.get("src"):
        out["portrait"] = img["src"]
    return out


class Links:
    """Rewrites tags in saved HTML for the wiki (see the module doc). `titles` is the set of tiddler titles the
    build makes, `char_titles` {ci: title}, `images` an images.ImageBox or None."""

    def __init__(self, gi: str, base_url: str, titles=frozenset(), char_titles=None, images=None,
                 post_title=None, thread_title=None):
        self.gi, self.base = str(gi), base_url.rstrip("/") + "/"
        self.titles, self.chars, self.images = titles, char_titles or {}, images
        self.post_title, self.thread_title = post_title, thread_title

    def target(self, href: str):
        """('wiki', title) | ('drop', None) | ('url', absolute address)."""
        url = urljoin(self.base, href.strip())
        u = urlparse(url)
        if u.netloc and u.netloc != urlparse(self.base).netloc:
            return "url", url
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if q.get("gi", self.gi) == self.gi:
            if u.path.endswith("gameinfo.php") and q.get("action") == "viewdescription" and q.get("ci") in self.chars:
                return "wiki", self.chars[q["ci"]]
            if u.path.endswith("display.cgi") and q.get("ti", "").isdigit() and self.thread_title:
                scope = "private" if q.get("priv") == "1" else "public"
                if u.fragment.isdigit() and self.post_title:
                    t = self.post_title(self.gi, scope, q["ti"], int(u.fragment))
                    if t in self.titles:
                        return "wiki", t
                t = self.thread_title(self.gi, scope, q["ti"])
                if t in self.titles:
                    return "wiki", t
        if _ACTION.search(u.path):
            return "drop", None
        return "url", url

    def image(self, src: str):
        """('tiddler', title, mime type) when embedded, else ('url', absolute address)."""
        url = urljoin(self.base, src.strip())
        hit = self.images.use(url) if self.images is not None else None
        return ("tiddler", *hit) if hit else ("url", url)

    def rewrite(self, tag: str, attrs: list):
        """(tag to emit or None to drop the tag but keep its content, attrs). Event handlers are always dropped."""
        attrs = [(k, v) for k, v in attrs if not k.lower().startswith("on")]
        if tag == "a":
            href = dict(attrs).get("href")
            if href is None or href.startswith("#"):
                return tag, attrs
            kind, val = self.target(href)
            if kind == "drop":
                return None, []
            if kind == "wiki":
                return "$link", [("to", val)]
            if dict(attrs).get("data-lightbox") is not None:
                emb = self.image(val)
                if emb[0] == "tiddler":
                    return tag, [(k, v) for k, v in attrs if k != "href"] + [("href", data_uri(emb[1], emb[2]))]
            return tag, [(k, v) for k, v in attrs if k != "href"] + [("href", val)]
        if tag == "img":
            src = dict(attrs).get("src")
            if src:
                emb = self.image(src)
                val = data_uri(emb[1], emb[2]) if emb[0] == "tiddler" else emb[1]
                return tag, [(k, v) for k, v in attrs if k != "src"] + [("src", val)]
        return tag, attrs


class Raw(str):
    """An attribute value written as is (a filtered attribute), not quoted."""


def data_uri(title: str, mime: str) -> Raw:
    """A wikitext attribute value that is the data URI of an image tiddler (base64 text)."""
    assert "]" not in title and "}" not in title, title
    return Raw(f"{{{{{{ [[{title}]get[text]addprefix[data:{mime};base64,]] }}}}}}")
