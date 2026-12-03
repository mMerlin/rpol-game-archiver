"""Raw files -> records (JSON Lines in data/build/<game>/). Reads saved files only; nothing is requested.

One record per post, thread, character, supporting page and image. A post record carries its body (the RUBB
source when the scraper got one, otherwise the rendered HTML); `raw_file` and `msg` locate the rendered page."""
import hashlib
import html as htmllib
import json
import os
import re
from collections import Counter
from pathlib import Path

from rpol_scrape import characters, discover, inventory, layout, plan, sources, store, thread

SUPPORT_KINDS = discover.SUPPORT_KINDS
_ROLL = re.compile(r"<span\b([^>]*)>\s*\[roll=([^\]\s]+)\]\s*</span>", re.I)
_TIP = re.compile(r"""data-tip\s*=\s*(?:'([^']*)'|"([^"]*)")""", re.I)


def eol(text: str) -> str:
    """RUBB source with the site's line-end convention applied: `\n` ends a line, with or without a `\r` before
    it, so every `\r` immediately before a `\n` is dropped. (The textarea gives `\r\n` at the end of typed
    text and a bare `\n` for a blank line, so a source can hold `\r\n\n`. Verified Nov 24, 2026 against the
    wire bytes of one edit form; RPoL renders `\r\n` as one break.) The raw sources.jsonl keeps the bytes."""
    return re.sub(r"\r(?=\n)", "", text)


def rolls_in(body_html: str) -> list:
    """The roll spans of a rendered post: the token id is the span's text, the hover text its data-tip."""
    out = []
    for m in _ROLL.finditer(body_html):
        tip = _TIP.search(m.group(1))
        out.append({"id": m.group(2), "tip": htmllib.unescape((tip.group(1) or tip.group(2)) if tip else "")})
    return out


def _chosen(pages: dict):
    """[(Message, raw file)] of one thread: the whole-thread copy when there is one, else the pages in order."""
    for mode in ("all", "paged"):
        items = []
        for (md, pg), (entry, tp) in sorted(pages.items(), key=lambda kv: (kv[0][1] or 0)):
            if md == mode:
                items += [(m, entry["file"]) for m in tp.messages]
        if items:
            return items, mode
    return [], ""


def _dedupe(items: list):
    """(kept items, numbers repeated identically, numbers repeated with differing content)."""
    seen, kept, same, differ = {}, [], [], []
    for m, f in items:
        first = seen.get(m.msg)
        if first is None:
            seen[m.msg] = m
            kept.append((m, f))
        elif first.body_hash() == m.body_hash() and first.posted == m.posted:
            if m.msg not in same:
                same.append(m.msg)
        else:
            kept.append((m, f))
            if m.msg not in differ:
                differ.append(m.msg)
    return kept, same, differ


def post_records(t, pages: dict, src_lines: dict, gi: str) -> tuple[list, dict]:
    """(post records, counts) for one thread. Pure: no files are read here."""
    items, mode = _chosen(pages)
    kept, same, differ = _dedupe(items)
    tp0 = next(iter(pages.values()))[1] if pages else None
    recs, counts, prev, seen_n = [], Counter(), 0, Counter()
    for pos, (m, rawfile) in enumerate(kept, 1):
        seen_n[m.msg] += 1
        flags = []
        gap = list(range(prev + 1, m.msg)) if m.msg > prev else []
        if gap:
            flags.append("gap-before")
        prev = max(prev, m.msg)
        if m.msg in same:
            flags.append("duplicate-same")
        if m.msg in differ:
            flags.append("duplicate-differs")
        line = src_lines.get(m.msg)
        body, btype, bsrc = m.body_html, "html", "html"
        if line and line.get("status") == sources.OK and m.msg in differ:
            flags.append("source-ambiguous")  # two different messages share the number and the link
        elif line and line.get("status") == sources.OK:
            body, btype, bsrc = eol(line["source"]), "rubb", line["via"]
            if line.get("post_author") and line["post_author"] != m.author:
                flags.append("source-author-differs")
        rec = {
            "game": gi, "scope": t.scope, "ti": t.ti, "thread_title": (tp0.title if tp0 and tp0.title else t.title),
            "msg": m.msg, "pos": pos, "ci": m.ci, "author": m.author, "posts_count": m.posts,
            "posted": m.posted, "subject": m.subject, "edited": m.edited,
            "_sidebar": {"sidebar_role": m.role, "sidebar_bio": m.bio, "sidebar_portrait": m.portrait},
            "rolls": rolls_in(m.body_html), "flags": flags, "gap": gap,
            "body": body, "body_type": btype, "body_source": bsrc, "raw_file": rawfile}
        if line and line.get("subject") is not None:
            rec["source_subject"] = line["subject"]
        recs.append(rec)
        counts[f"source:{bsrc}"] += 1
        counts["posts"] += 1
        counts["rolls"] += len(rec["rolls"])
        for f in flags:
            counts[f"flag:{f}"] += 1
    counts["identical_repeats_dropped"] = len(same)
    return recs, dict(counts) | {"mode": mode}


def sidebar_by_author(recs: list) -> dict:
    """author key (the `ci`, or the name when the post has no `ci`) -> {"fixed": {field: value}, "varies": [field]}.
    A sidebar field (role, bio lines) that is the same on every post by the author belongs to the character.
    One that changes (a role change, a health track in the tagline) stays on the posts that show it."""
    seen = {}
    for r in recs:
        for f, v in r["_sidebar"].items():
            seen.setdefault(r["ci"] or r["author"], {}).setdefault(f, []).append(json.dumps(v, ensure_ascii=False))
    out = {}
    for key, fields in seen.items():
        fixed = {f: json.loads(vs[0]) for f, vs in fields.items() if len(set(vs)) == 1}
        out[key] = {"fixed": fixed, "varies": sorted(f for f in fields if f not in fixed)}
    return out


def _sidebar_row(entry) -> dict:
    entry = entry or {"fixed": {}, "varies": []}
    return {**entry["fixed"], "sidebar_varies": entry["varies"]}


_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_STAMP = re.compile(r"^(\d\d):(\d\d), (\w{3})\w* (\d\d) (\w{3})\w*(?: (\d{4}))?$")


def activity(stamp: str, ref_year: int = 2026) -> str:
    """`YYYY-MM-DD HH:MM` for a list time such as "07:31, Sat 02 Oct 2021" ("" when there is none). The shortest
    form, for this year's posts, has no year: the latest year up to `ref_year` in which that date is that weekday.
    The list times are in the viewer's zone, so the result is for ordering, not an exact UTC time."""
    import datetime
    m = _STAMP.match((stamp or "").strip())
    if not m or m.group(5).lower() not in _MONTHS:
        return ""
    hh, mm, wd, day, mon, year = m.groups()
    mon = _MONTHS[mon.lower()]
    days = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
    years = [int(year)] if year else range(ref_year, ref_year - 8, -1)
    for y in years:
        try:
            d = datetime.date(y, mon, int(day))
        except ValueError:
            continue
        if year or days[d.weekday()] == wd.lower():
            return f"{y}-{mon:02d}-{int(day):02d} {hh}:{mm}"
    return ""


_POSTED = re.compile(r"^\w{3} (\d{1,2}) (\w{3})\w* (\d{4}) at (\d\d):(\d\d)$")


def posted_activity(stamp: str) -> str:
    """`YYYY-MM-DD HH:MM` for a post's own time such as "Fri 6 Sep 2019 at 09:54" ("" when there is none)."""
    m = _POSTED.match((stamp or "").strip())
    if not m or m.group(2).lower() not in _MONTHS:
        return ""
    day, mon, year, hh, mm = m.groups()
    return f"{year}-{_MONTHS[mon.lower()]:02d}-{int(day):02d} {hh}:{mm}"


def thread_record(t, n_posts: int, mode: str, checks: list, recs: list | None = None) -> dict:
    d = t.as_dict()
    for k in ("details", "url", "page", "date"):
        d.pop(k, None)
    d.update(posts=n_posts, saved_mode=mode, check_items=checks,
             activity=activity(t.last_reply) or activity(t.posted)
             or max((posted_activity(r["posted"]) for r in recs or []), default=""))
    return d


def write_jsonl(path: Path, rows: list) -> None:
    """Atomic and deterministic: the same rows always give the same bytes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
    os.replace(tmp, path)


def read_jsonl(path: Path) -> list:
    if not path.exists():
        return []
    # split on "\n" only: str.splitlines() also splits at U+2028, U+0085 and others, which can sit unescaped in a string
    return [json.loads(x) for x in path.read_text(encoding="utf8").split("\n") if x.strip()]


def build_dir(cfg) -> Path:
    gd = store.find_game_dir(cfg.raw_root, cfg.game)
    return cfg.data_dir / "build" / (gd.name if gd else cfg.game)


def _character_pages(st) -> dict:
    out = {}
    for e in st.latest().values():
        if e["kind"] in ("character-desc", "character-info") and plan.is_done(e) and e.get("file"):
            out.setdefault(e["ids"]["ci"], {})[e["kind"].split("-")[1] + "_file"] = e["file"]
    return out


def parse(cfg, st, log=print, only_scope=None, only_threads=None) -> dict:
    """Write every record file; returns the report dict (also saved as build-report.json)."""
    out = build_dir(cfg)
    stores = {layout.GAME: st, layout.ACCOUNT: None}
    threads, _ = inventory.build(stores)
    report = {"game": cfg.game, "scopes": {}, "unsaved_threads": [], "unlisted_saved_threads": []}
    written, thread_rows, every = set(), [], []
    saved = set(thread.saved_threads(st))
    listed = {(t.scope, t.ti) for t in threads}
    report["unlisted_saved_threads"] = sorted(f"{s}/{ti}" for s, ti in saved - listed)
    partial = bool(only_scope or only_threads)
    for t in threads:
        if only_scope and t.scope != only_scope or only_threads and t.ti not in only_threads:
            continue
        sc = report["scopes"].setdefault(t.scope, Counter())
        if (t.scope, t.ti) not in saved:
            report["unsaved_threads"].append(f"{t.scope}/{t.ti}")
            continue
        pages = thread.saved_pages(st, t.scope, t.ti)
        src = sources.read_lines(sources.path_for(st.base, t.scope, t.ti, t.title))
        recs, counts = post_records(t, pages, src, cfg.game)
        checks = [x for x in thread.check_thread(pages, None if t.replies is None else t.replies + 1)
                  if x.startswith("CHECK")]
        name = Path(layout.thread_folder(st.base, plan.make_task("thread-page", "/", ti=t.ti, scope=t.scope,
                                                                title=t.title))).name
        rel = f"posts/{t.scope}/{name}.jsonl"
        every.append((rel, recs))
        written.add(rel)
        thread_rows.append(thread_record(t, len(recs), counts.pop("mode"), checks, recs))
        sc["threads"] += 1
        sc.update(counts)
    table = sidebar_by_author([r for _, recs in every for r in recs])
    for rel, recs in every:
        for r in recs:
            side = r.pop("_sidebar")
            for f in table[r["ci"] or r["author"]]["varies"]:
                r[f] = side[f]
        write_jsonl(out / rel, recs)
    if partial:  # the files that span the whole game are only rewritten by a full run
        report["partial"] = True
        return report
    posts_dir = out / "posts"
    for p in posts_dir.rglob("*.jsonl") if posts_dir.exists() else []:
        if str(p.relative_to(out)) not in written:
            p.unlink()
    thread_rows.sort(key=lambda r: (r["scope"], int(r["ti"])))
    write_jsonl(out / "threads.jsonl", thread_rows)

    chars, anonymous = characters.build(st, cfg)
    pages = _character_pages(st)
    rows = [{**c.as_dict(), "threads_list": sorted(f"{s}/{ti}" for s, ti in c.threads), **pages.get(c.ci, {}),
             **_sidebar_row(table.get(c.ci))} for c in chars]
    rows += [{"ci": "", "name": n, "status": "no-character-id", "posts": k, **_sidebar_row(table.get(n))}
             for n, k in sorted(anonymous.items())]
    write_jsonl(out / "characters.jsonl", rows)
    prow, irow = [], []
    for e in sorted(st.latest().values(), key=lambda e: e["key"]):
        if e["kind"] in SUPPORT_KINDS and plan.is_done(e) and e.get("file"):
            prow.append({"kind": e["kind"], "ids": e.get("ids", {}), "url": e["url"], "file": e["file"]})
        elif e["kind"] == "image":
            irow.append({"url": e["url"], "status": e.get("status"), "file": e.get("file"), "bytes": e.get("bytes"),
                         "note": e.get("note")})
    write_jsonl(out / "pages.jsonl", prow)
    write_jsonl(out / "images.jsonl", irow)
    report["scopes"] = {k: dict(v) for k, v in report["scopes"].items()}
    report["characters"] = {"records": len(chars), "deleted": sum(c.status == "deleted" for c in chars),
                            "no_character_id_names": len(anonymous), "no_character_id_posts": sum(anonymous.values())}
    report["pages"], report["images"] = len(prow), {"records": len(irow), "failed": sum(1 for r in irow if r["status"] != 200)}
    (out / "build-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                                           encoding="utf8")
    return report


def rendered_bodies(cfg, st, only_scope=None, only_threads=None):
    """Yield (scope, ti, pos, msg, html): the site's rendered body of every kept post, in the same order and with
    the same `pos` as the post records. Reads the saved thread pages (the records do not keep the HTML)."""
    threads, _ = inventory.build({layout.GAME: st, layout.ACCOUNT: None})
    saved = set(thread.saved_threads(st))
    for t in threads:
        if (t.scope, t.ti) not in saved or only_scope and t.scope != only_scope \
                or only_threads and t.ti not in only_threads:
            continue
        items, _mode = _chosen(thread.saved_pages(st, t.scope, t.ti))
        kept, _same, _differ = _dedupe(items)
        for pos, (m, _f) in enumerate(kept, 1):
            yield t.scope, t.ti, pos, m.msg, m.body_html
