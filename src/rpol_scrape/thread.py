"""Parse a saved thread page into messages, and check saved threads for completeness."""
import hashlib
import re
from dataclasses import asdict, dataclass, field
from urllib.parse import parse_qs, urlparse

from bs4 import BeautifulSoup

_WS = re.compile(r"\s+")
PAGE_SIZE = 25  # posts per thread page on the site (confirmed)


@dataclass
class Message:
    msg: int
    author: str = ""
    ci: str = ""
    role: str = ""  # player, GM or NPC
    posts: int | None = None  # the author's running post count at that time
    bio: list = field(default_factory=list)
    posted: str = ""  # as shown, for example "Wed 24 Jun 2026 at 01:20"
    subject: str = ""
    body_html: str = ""  # inner HTML of the message body; stage 2 converts it
    edited: str = ""
    links: dict = field(default_factory=dict)  # PM, rMail, Info, quote, reply, plus edit/delete on own posts
    portrait: str = ""  # address of the portrait shown beside the post, if any

    def body_hash(self) -> str:
        return hashlib.sha256(self.body_html.encode()).hexdigest()[:12]

    def as_dict(self):
        return asdict(self)


@dataclass
class ThreadPage:
    title: str = ""
    starter: str = ""
    group: str = ""
    closed: bool = False  # from the header text; unverified on a closed thread page
    mode: str = "unknown"  # "all" (whole thread) or "paged"
    page: tuple | None = None  # (current, total) from the page bar of a paged view
    all_disabled: bool = False  # the site says viewing all messages is disabled (over the post limit)
    messages: list = field(default_factory=list)


def _text(el) -> str:
    return _WS.sub(" ", el.get_text(" ")).strip() if el is not None else ""


def _one(el, cls, tag):
    """First `tag` inside the first element of class `cls` (find is much faster than CSS select)."""
    box = el.find(class_=cls)
    return box.find(tag) if box is not None else None


def _all(el, cls, tag):
    return [t for box in el.find_all(class_=cls) for t in box.find_all(tag)]


def _message(div) -> Message | None:
    num = None
    for li in _all(div, "messageheader", "li"):
        m = re.search(r"msg\s*#\s*(\d+)", li.get_text())
        if m:
            num = int(m.group(1))
            break
    body = div.find(class_="messagebody")
    if num is None and body is not None and (body.get("id") or "").startswith("msg"):
        num = int(body["id"][3:]) if body["id"][3:].isdigit() else None
    if num is None:
        return None
    msg = Message(msg=num)
    # A current character's name is a link; a deleted character's is plain text, and only the
    # portrait link then carries the character id. Take the name from the author element either way.
    box = div.find(class_="messageauthor")
    if box is not None:
        msg.author = _text(box)
    for link in ([box.find("a")] if box is not None and box.find("a") else []) + \
            ([div.find("a", class_="characterportrait")] if div.find("a", class_="characterportrait") else []):
        ci = (parse_qs(urlparse(link.get("href", "")).query).get("ci") or [""])[0]
        if ci:
            msg.ci = ci
            break
    pic = div.find("a", class_="characterportrait")
    img = pic.find("img") if pic is not None else None
    if img is not None and img.get("src"):
        msg.portrait = img["src"]
    det = _text(div.find(class_="characterdetails"))
    m = re.match(r"(?P<role>.+?),\s*(?P<posts>[\d,]+)\s+posts?", det)
    if m:
        msg.role, msg.posts = m.group("role"), int(m.group("posts").replace(",", ""))
    else:
        msg.role = det
    msg.bio = [_text(b) for b in div.find_all(class_="characterbio")]
    auth = div.find(class_="authoringdetails")
    if auth is not None:  # the time is the loose text inside the block, not inside child elements
        msg.posted = _WS.sub(" ", " ".join(s.strip() for s in auth.find_all(string=True, recursive=False))).strip()
    msg.subject = _text(_one(div, "messagetitle", "h2"))
    if body is not None:
        msg.body_html = body.decode_contents().strip()
        sysmsg = body.find(class_="systemmessage")
        msg.edited = _text(sysmsg) if sysmsg and "edited" in sysmsg.get_text() else ""
    msg.links = {_text(a): a["href"] for a in _all(div, "horizontal-list", "a") if a.get("href")}
    return msg


def parse_page(body: bytes) -> ThreadPage:
    soup = BeautifulSoup(body, "lxml")
    tp = ThreadPage()
    head = soup.select_one(".threadheader")
    if head is not None:
        tp.title = _text(head.select_one("h1"))
        spans = [_text(s) for s in head.select(".threaddetails span")]
        tp.starter = next((s[len("Posted by "):] for s in spans if s.startswith("Posted by ")), "")
        tp.group = next((s[len("For group "):] for s in spans if s.startswith("For group ")), "")
        tp.closed = bool(re.search(r"\bclosed\b", head.get_text(), re.I))
    nav = _text(soup.select_one(".topthreadnav"))
    if "showing entire thread" in nav:
        tp.mode = "all"
    else:
        m = re.search(r"Page:\s*(\d+)\s*of\s*(\d+)", nav)
        if m:
            tp.mode, tp.page = "paged", (int(m.group(1)), int(m.group(2)))
    tp.all_disabled = "Viewing all messages has been disabled" in soup.get_text()
    tp.messages = [x for x in (_message(d) for d in soup.select("div.message")) if x]
    return tp


# ---- whole-thread view that did not work ----

FALLBACK_MIN = 900  # replies + 1 from which a failed whole-thread request falls back to paging
UNUSABLE = "unusable"  # manifest note prefix for a saved show=all response that cannot be used


def unusable_reason(tp: "ThreadPage", expected: int | None) -> str | None:
    """Why a show=all response cannot be trusted as the whole thread (None when it looks fine).

    RPoL documents that show=all stops working above about 1000 messages. What the failure looks
    like is not known, so every sign is checked: no messages, no whole-thread marker, or the
    numbering ending well before the list's count (replies + 1).
    """
    if tp.all_disabled:  # seen on a real thread over 1,000 messages
        return "the site disabled the whole-thread view (over its 1,000 message limit)"
    if not tp.messages:
        return "no messages found"
    if tp.mode != "all":
        return "no whole-thread marker (the page is not the entire thread)"
    last = max(m.msg for m in tp.messages)
    if expected is not None and last < expected - 3:
        return f"ends at msg #{last} but the list says {expected} messages (truncated?)"
    return None


# ---- checking saved threads ----

def saved_pages(store, scope: str, ti: str) -> dict:
    """{(mode, page): (manifest entry, ThreadPage)} for one thread, from the manifest."""
    out = {}
    for e in store.latest().values():
        ids = e.get("ids", {})
        if e["kind"] == "thread-page" and e.get("status") == 200 and e.get("file") \
                and not (e.get("note") or "").startswith(UNUSABLE) and ids.get("ti") == ti and ids.get("scope") == scope:
            out[(ids.get("mode", "paged"), ids.get("page"))] = (e, parse_page(store.read_file(e["file"])))
    return out


def unusable_notes(store, scope: str, ti: str) -> list:
    """Notes of saved show=all responses that were set aside for this thread."""
    return [e["note"] for e in store.latest().values()
            if e["kind"] == "thread-page" and (e.get("note") or "").startswith(UNUSABLE)
            and e.get("ids", {}).get("ti") == ti and e.get("ids", {}).get("scope") == scope]


def saved_threads(store) -> list:
    """(scope, ti) of every thread with at least one saved page, in a stable order."""
    seen = {(e["ids"]["scope"], e["ids"]["ti"]) for e in store.latest().values()
            if e["kind"] == "thread-page" and e.get("status") == 200 and "ti" in e.get("ids", {})}
    return sorted(seen)


def dedupe(messages: list) -> tuple[list, list, list]:
    """(messages with identical repeats dropped, repeated numbers that were identical, repeated
    numbers whose copies differ). The site sometimes renders one message twice; the copies are
    kept in the raw page and only the first is used. Differing copies are left in for a look."""
    seen, out, same, differ = {}, [], [], []
    for m in messages:
        first = seen.get(m.msg)
        if first is None:
            seen[m.msg] = m
            out.append(m)
        elif first.body_hash() == m.body_hash() and first.posted == m.posted:
            if m.msg not in same:
                same.append(m.msg)
        else:
            out.append(m)
            if m.msg not in differ:
                differ.append(m.msg)
    return out, same, differ


def check_thread(pages: dict, expected_messages: int | None = None) -> list[str]:
    """Report lines for one thread: 'ok:' lines are fine, 'CHECK:' lines need a look."""
    out = []
    by_mode = {}
    for (mode, page), (_, tp) in sorted(pages.items(), key=lambda kv: (kv[0][0], kv[0][1] or 0)):
        by_mode.setdefault(mode, []).append((page, tp))
    if not by_mode:
        return ["CHECK: no saved pages"]
    msgs_by_mode = {}
    for mode, plist in by_mode.items():
        msgs, same, differ = dedupe([m for _, tp in plist for m in tp.messages])
        msgs_by_mode[mode] = msgs
        if same:
            out.append(f"note: {mode}: message number(s) {same[:10]} shown twice, identical copies "
                       "(a site rendering glitch); counted once")
        nums = [m.msg for m in msgs]
        have = set(nums)
        # Seen on a real thread: the site labels two different messages "#264" and shows no
        # "#265". Both are real posts, so both are kept; the numbering is the site's glitch.
        mislabeled = [n for n in differ if n + 1 not in have]
        if mislabeled:
            out.append(f"note: {mode}: number(s) {mislabeled[:10]} labelled on two different messages "
                       "and the next number is missing (a site numbering glitch); both kept")
        if set(differ) - set(mislabeled):
            out.append(f"CHECK: {mode}: message number(s) {sorted(set(differ) - set(mislabeled))[:10]} "
                       "appear twice with different content")
        flat = [n for n in nums if n not in differ]  # numbers shown twice are judged above
        if flat != sorted(flat) or len(set(flat)) != len(flat):
            out.append(f"CHECK: {mode}: message numbers repeat or are out of order")
        label = f"{mode}: {len(msgs)} messages" + (f" (#{min(nums)}..#{max(nums)})" if nums else "")
        entries = [e for (m_, _), (e, _) in pages.items() if m_ == mode]
        size, secs = sum(e.get("bytes", 0) for e in entries), sum(e.get("elapsed", 0) for e in entries)
        out.append("ok: " + label + (f" on {len(plist)} page(s)" if mode == "paged" else "")
                   + f"; {len(entries)} request(s), {size} bytes, {secs:.1f}s")
        gaps = sorted(set(range(1, max(nums) + 1)) - set(nums)) if nums else []
        if gaps:
            # a deleted post leaves a gap (confirmed on a real thread); a page lost in paged
            # mode is caught by the page checks below, so a gap is only a note
            out.append(f"note: {mode}: {len(gaps)} number(s) missing: {gaps[:10]}{'...' if len(gaps) > 10 else ''} "
                       "(deleted posts)")
        if mode == "paged":
            total = max((tp.page[1] for _, tp in plist if tp.page), default=None)
            have = sorted(p for p, _ in plist if p)
            if total and have != list(range(1, total + 1)):
                out.append(f"CHECK: paged: pages saved {have}, the page bar says {total}")
            # The site fills every page except the FIRST: page 1 holds the remainder, so
            # it may be short and every later page has exactly PAGE_SIZE messages.
            for p, tp in plist:
                n = len(tp.messages)
                if n and ((p or 1) > 1 and n != PAGE_SIZE or n > PAGE_SIZE):
                    out.append(f"CHECK: paged: page {p} has {n} messages, expected "
                               f"{PAGE_SIZE}{' or fewer' if (p or 1) == 1 else ''}")
        if expected_messages is not None and len(msgs) != expected_messages and nums \
                and max(nums) == expected_messages and len(msgs) == expected_messages - len(gaps):
            out.append(f"ok: {mode}: {len(msgs)} messages, the list says {expected_messages}; "
                       f"explained by the missing number(s) {gaps[:10]}")
        elif expected_messages is not None and len(msgs) > expected_messages:
            # More messages than replies + 1: seen on a real thread (cause unknown), so the
            # list count is only a hint. Informational; the saved page is the truth.
            out.append(f"note: {mode}: {len(msgs)} messages, the list says {expected_messages} "
                       f"(replies + 1); {len(msgs) - expected_messages} more than counted, cause unknown")
        elif expected_messages is not None and len(msgs) != expected_messages:
            out.append(f"CHECK: {mode}: {len(msgs)} messages, the list says {expected_messages} "
                       "(replies + 1; a deleted post would explain a shortfall)")
    if len(msgs_by_mode) > 1:
        a, b = (dict((m.msg, m.body_hash()) for m in v) for v in list(msgs_by_mode.values())[:2])
        same = a == b
        out.append("ok: modes agree on every message and body" if same else
                   f"CHECK: modes differ: only in one: {sorted(set(a) ^ set(b))[:10]}, "
                   f"different bodies: {sorted(n for n in set(a) & set(b) if a[n] != b[n])[:10]}")
    return out
