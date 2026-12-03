"""RUBB sources (stage 1b): the original text of each post, one request per post.

The rendered HTML of a post is not the RUBB it was written in. Two plain GET links open a form
whose textarea holds the source: "edit" (your own posts, any thread) and "quote" (other authors'
posts, open threads only). The scraper only ever GETs these forms; it never submits one.

Results go to `sources.jsonl` in the thread's folder, append-only, one line per post. The last line
for a post wins, a torn last line is ignored, and a post that already has a line is not requested
again, so a stopped run simply continues."""
import html
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urljoin, urlparse

from . import layout, safety, thread
from .client import LoginExpired, RateLimited

FILE = "sources.jsonl"
OK, NONE, NO_SOURCE = "ok", "none", "no-source"
# the only parameters a source link may carry; anything else (action=delete, ...) is refused
_PARAMS = {"gi", "ti", "mi", "q", "priv", "pos", "reply", "subject", "ci"}

_TEXTAREA = re.compile(rb"<textarea\b[^>]*\bid=['\"]messagetext['\"][^>]*>(.*?)</textarea>", re.I | re.S)
_SUBJECT = re.compile(rb"<input\b[^>]*\bname=['\"]subject['\"][^>]*\bvalue=['\"]([^'\"]*)['\"]", re.I)
_QUOTE = re.compile(r"^\s*<quote(?:\s+([^>]*))?>(.*)</quote>\s*$", re.S)


@dataclass
class Item:
    msg: int
    via: str  # "edit", "quote" or "none"
    url: str = ""
    reason: str = ""
    author: str = ""  # the post's author as shown on the page


def safe_source_url(href: str, base: str) -> str | None:
    """Absolute URL of a message-form link, or None unless it is a plain edit/quote link."""
    url = urljoin(base.rstrip("/") + "/", href)
    u = urlparse(url)
    if u.path != "/message.cgi" or not safety.is_allowed(url, base):
        return None
    q = parse_qs(u.query, keep_blank_values=True)
    if set(q) - _PARAMS or not ({"mi", "q"} & set(q)):
        return None
    return url


def plan_thread(pages: dict, closed: bool, base: str) -> list:
    """What to do for each post of one saved thread (pure: no requests, no files)."""
    msgs = []
    for mode in ("all", "paged"):  # prefer the whole-thread copy
        msgs = [m for (md, _), (_, tp) in sorted(pages.items(), key=lambda kv: (kv[0][1] or 0)) if md == mode
                for m in tp.messages]
        if msgs:
            break
    msgs, _same, _ = thread.dedupe(msgs)
    counts = {}
    for m in msgs:
        counts[m.msg] = counts.get(m.msg, 0) + 1
    out, first_seen = [], set()
    for m in msgs:
        if counts[m.msg] > 1 and m.msg in first_seen:
            out.append(Item(m.msg, "none", reason="the same number is on two different messages; the link is ambiguous", author=m.author))
            continue
        first_seen.add(m.msg)
        edit = safe_source_url(m.links["edit"], base) if m.links.get("edit") else None
        quote = safe_source_url(m.links["quote"], base) if m.links.get("quote") else None
        if edit:
            out.append(Item(m.msg, "edit", edit, author=m.author))
        elif quote and not closed:
            out.append(Item(m.msg, "quote", quote, author=m.author))
        elif quote:
            out.append(Item(m.msg, "none", reason="another author's post in a closed thread", author=m.author))
        else:
            out.append(Item(m.msg, "none", reason="no edit or quote link", author=m.author))
    return out


def parse_form(body: bytes) -> dict:
    """The source (and subject) from a message form page. `source` is None when there is no textarea
    (for example "Sorry, this thread is closed."); `reason` then holds the page's visible text."""
    m = _TEXTAREA.search(body)
    if m is None:
        text = re.sub(r"\s+", " ", html.unescape(re.sub(rb"<[^>]+>", b" ", re.sub(
            rb"<(script|style)\b.*?</\1>", b"", body, flags=re.S | re.I)).decode("utf8", "replace"))).strip()
        return {"source": None, "reason": text[:300]}
    text = html.unescape(m.group(1).decode("utf8", "replace"))
    if text.startswith("\r\n"):  # a browser drops one newline straight after <textarea>
        text = text[2:]
    elif text.startswith("\n"):
        text = text[1:]
    out = {"source": text}
    s = _SUBJECT.search(body)
    if s:
        out["subject"] = html.unescape(s.group(1).decode("utf8", "replace"))
    return out


def unwrap_quote(text: str) -> str:
    """The post text with the quote wrapper removed, leading blank lines dropped and trailing white
    space trimmed. Text with no wrapper only has the blank lines and trailing white space trimmed."""
    m = _QUOTE.match(text)
    body = m.group(2) if m else text
    return body.lstrip("\r\n").rstrip()


# ---- the append-only file ----

def path_for(base: Path, scope: str, ti: str, title: str | None) -> Path:
    task = SimpleNamespace(ids={"ti": ti, "scope": scope, "title": title})
    return Path(base) / layout.thread_folder(base, task) / FILE


def read_lines(path: Path) -> dict:
    """msg -> last line, ignoring a torn or unreadable line."""
    out = {}
    if not path.exists():
        return out
    for raw in path.read_bytes().split(b"\n"):
        try:
            line = json.loads(raw)
            out[line["msg"]] = line
        except (ValueError, KeyError, TypeError):
            continue
    return out


def append_line(path: Path, line: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    prefix = ""
    if path.exists() and path.stat().st_size:
        with open(path, "rb") as f:
            f.seek(-1, 2)
            if f.read(1) != b"\n":  # torn last line: start a fresh one
                prefix = "\n"
    with open(path, "a", encoding="utf8") as f:
        f.write(prefix + json.dumps(line, ensure_ascii=False, sort_keys=True) + "\n")


def summary(cfg, store, inv_threads) -> dict:
    """What the sources files hold, and what is still to request (no requests are made)."""
    out = {"ok": 0, "none": 0, "no-source": 0, "files": 0, "to_request": 0}
    for t in inv_threads:
        pages = thread.saved_pages(store, t.scope, t.ti)
        if not pages:
            continue
        lines = read_lines(path_for(store.base, t.scope, t.ti, t.title))
        if lines:
            out["files"] += 1
        for l in lines.values():
            out[l.get("status", OK)] = out.get(l.get("status", OK), 0) + 1
        out["to_request"] += sum(1 for it in plan_thread(pages, t.closed, cfg.base_url)
                                 if it.via != "none" and is_pending(it, lines.get(it.msg), False))
    return out


def is_pending(item: Item, line: dict | None, retry_failed: bool) -> bool:
    if line is None:
        return True
    if line.get("status") == NONE and item.via != "none":
        return True  # noted as not obtainable, but there is a way now (the thread was reopened, say)
    return retry_failed and line.get("status") == NO_SOURCE


# ---- running ----

@dataclass
class Options:
    max_requests: int = 10
    dry_run: bool = False
    retry_failed: bool = False
    threads: list | None = None  # ti values to limit to
    scopes: tuple = ("public",)


@dataclass
class Result:
    requests: int = 0
    saved: int = 0
    none_recorded: int = 0
    no_source: int = 0
    failed: int = 0
    pending: int = 0
    reason: str = "done"
    exit_code: int = 0


def run(cfg, client, store, inv_threads, opts: Options, log=print, now=None) -> Result:
    """Fetch the sources still missing for the saved threads. `inv_threads` are the inventory Threads."""
    from . import runner
    now = now or (lambda: datetime.now(timezone.utc))
    res = Result()
    todo = []
    for t in inv_threads:
        if t.scope not in opts.scopes or (opts.threads and t.ti not in opts.threads):
            continue
        pages = thread.saved_pages(store, t.scope, t.ti)
        if not pages:
            continue
        path = path_for(store.base, t.scope, t.ti, t.title)
        lines = read_lines(path)
        items = plan_thread(pages, t.closed, cfg.base_url)
        for it in items:
            if is_pending(it, lines.get(it.msg), opts.retry_failed):
                todo.append((path, t, it))
    for path, t, it in todo:  # posts that need no request are recorded straight away
        if it.via == "none" and not opts.dry_run:
            append_line(path, {"msg": it.msg, "via": "none", "status": NONE, "reason": it.reason,
                               "post_author": it.author,
                               "fetched": now().isoformat(timespec="seconds")})
            res.none_recorded += 1
    todo = [x for x in todo if x[2].via != "none"]
    res.pending = len(todo)
    if opts.dry_run:
        by = {}
        for _, t, it in todo:
            by[(t.scope, t.ti, it.via)] = by.get((t.scope, t.ti, it.via), 0) + 1
        log(f"dry run: {len(todo)} request(s) pending")
        for (sc, ti, via), n in sorted(by.items())[:20]:
            log(f"  {sc} thread {ti}: {n} by {via}")
        return res
    consecutive = 0
    for path, t, it in todo:
        if cfg.stop_file.exists():
            res.reason = "stop-file"
            break
        if res.requests >= opts.max_requests:
            res.reason = "max-requests"
            break
        try:
            r = client.fetch(it.url, popup=True)  # the form page may not carry the site menu
        except LoginExpired:
            res.reason, res.exit_code = "login-expired", runner.EXIT_LOGIN
            log(f"login check failed for {it.url}: no logged-in session. Refresh the cookie file and run again.")
            return res
        except RateLimited:
            res.reason, res.exit_code = "rate-limited", runner.EXIT_RATE
            log("HTTP 429 persisted after back-off; stopping.")
            return res
        res.requests += 1
        fetched = now().isoformat(timespec="seconds")
        if r.status != 200:  # transient: nothing is recorded, so the next run asks again
            res.failed += 1
            consecutive += 1
            log(f"failed ({r.status}) {t.scope} thread {t.ti} msg {it.msg}")
            if consecutive >= cfg.max_consecutive_failures:
                res.reason, res.exit_code = "too-many-failures", runner.EXIT_FAILURES
                log(f"{consecutive} failures in a row; stopping.")
                return res
            continue
        consecutive = 0
        form = parse_form(r.body)
        line = {"msg": it.msg, "via": it.via, "post_author": it.author, "url": it.url, "fetched": fetched, "elapsed": r.elapsed}
        if form["source"] is None:
            line.update(status=NO_SOURCE, reason=form["reason"])
            res.no_source += 1
        else:
            src = unwrap_quote(form["source"]) if it.via == "quote" else form["source"]
            line.update(status=OK, source=src)
            if form.get("subject") is not None:
                line["subject"] = form["subject"]
            res.saved += 1
        append_line(path, line)
        log(f"[{res.requests}] {t.scope} thread {t.ti} msg {it.msg} via {it.via}: {line['status']}")
    res.pending = len([1 for p, t, it in todo if it.msg not in read_lines(p)])
    return res
