import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

import json

from . import __version__
from . import config, cookies, discover, games, inventory, layout, login, plan, runner, safety, store, thread
from .client import Client


def _parser():
    p = argparse.ArgumentParser(prog="rpol-scrape", description="Collect RPoL pages (stage 1).")
    p.add_argument("--version", action="version", version=f"rpol-scrape {__version__}")
    p.add_argument("--game", help="game id or (part of) its name; or RPOL_GAME. Omit to pick from a list")
    p.add_argument("--data-dir", help="data folder (default ./data, or RPOL_DATA)")
    p.add_argument("--cookie-file", help="cookie file (default ~/.config/rpol-scrape/cookie.txt)")
    p.add_argument("--delay", type=float, help="seconds between requests (default 2)")
    p.add_argument("--game-name", help="override the game folder name")
    sub = p.add_subparsers(dest="cmd", required=True)
    lg = sub.add_parser("login", help="open a separate Chrome profile, log in, save the cookie file")
    lg.add_argument("--port", type=int, help="debug port; an already running debug browser is reused")
    lg.add_argument("--profile", help="folder for the browser's own profile (default: a separate profile under ~/.config/rpol-scrape)")
    lg.add_argument("--close", action="store_true", help="close the browser afterwards")
    gm = sub.add_parser("games", help="list your games (from the saved home page)")
    gm.add_argument("--refresh", action="store_true", help="fetch the home page again (1 request)")
    r = sub.add_parser("run", help="continue: do the remaining work")
    r.add_argument("--max-requests", type=int, default=10, help="network requests this run (default 10)")
    r.add_argument("--kinds", help="comma-separated page kinds to fetch")
    r.add_argument("--stop-after", metavar="KIND", help="stop once no pages of this kind are left to fetch, before the "
                   "pages of other kinds (for example thread-page)")
    r.add_argument("--dry-run", action="store_true", help="show what is pending; no requests")
    r.add_argument("--refetch", metavar="KIND_OR_URL", help="fetch again although saved: every page of a kind, or one "
                   "page by its address")
    r.add_argument("--retry-failed", action="store_true", help="fetch again the pages whose last attempt failed")
    r.add_argument("--thread", metavar="TI[,TI]", help="fetch these threads (ids from `inventory`)")
    r.add_argument("--scope", choices=["public", "private", "both"], default="public",
                   help="which threads: public (default), private, or both (both only with --all-threads)")
    r.add_argument("--mode", choices=["all", "paged"], default="all",
                   help="with --thread: whole-thread view (show=all) or page by page (default all)")
    r.add_argument("--supporting", action="store_true",
                   help="also fetch the supporting pages: game information, cast, character pages, "
                        "your character details, map, dice roller and rolls, scratchpad")
    r.add_argument("--images", action="store_true",
                   help="also fetch every image the saved pages refer to (portraits, map, images in posts; "
                        "other hosts included, public addresses only; site furniture left out)")
    r.add_argument("--all-threads", action="store_true",
                   help="fetch every thread of the chosen scope in the inventory; show=all first, "
                        "paged if it proves unusable")
    sub.add_parser("status", help="counts per kind: done, pending, failed; threads needing a look")
    ck = sub.add_parser("check", help="check saved thread pages: counts, numbering, pages, modes agree")
    ck.add_argument("--thread", metavar="TI", help="one thread id (default: every saved thread)")
    ck.add_argument("--scope", choices=["public", "private"], default="public",
                    help="scope of the thread given with --thread (default public)")
    iv = sub.add_parser("inventory", help="list the threads found on the saved list pages")
    iv.add_argument("--scope", choices=["public", "private"], help="only public or only private threads")
    iv.add_argument("--json", action="store_true", help="machine-readable output")
    sub.add_parser("images", help="list the images referenced by the saved supporting pages (no requests)")
    rl = sub.add_parser("relabel", help="rename saved character files so the description and info files "
                                        "of a character share the best known name (no requests)")
    rl.add_argument("--apply", action="store_true", help="do the renames (default: only list them)")
    so = sub.add_parser("sources", help="fetch the RUBB source of each saved post (one GET per post: edit "
                                        "link on your posts, quote link on others' in open threads)")
    so.add_argument("--thread", metavar="TI[,TI]", help="only these threads")
    so.add_argument("--scope", choices=["public", "private", "both"], default="public",
                    help="which threads: public (default), private or both")
    so.add_argument("--max-requests", type=int, default=10, help="network requests this run (default 10)")
    so.add_argument("--dry-run", action="store_true", help="count what is pending; no requests")
    so.add_argument("--retry-failed", action="store_true", help="ask again for posts whose form had no text")
    up = sub.add_parser("update", help="bring a finished archive up to date: thread lists again, then only "
                                       "the threads that changed or are new")
    up.add_argument("--max-requests", type=int, default=50, help="network requests this run (default 50)")
    up.add_argument("--scope", choices=["public", "private", "both"], default="both",
                    help="which threads to bring up to date (default both)")
    up.add_argument("--no-lists", action="store_true",
                    help="do not fetch the lists again (continue an update that already did)")
    up.add_argument("--supporting", action="store_true", help="also fetch the supporting pages again")
    up.add_argument("--images", action="store_true", help="also fetch images not yet saved")
    up.add_argument("--dry-run", action="store_true",
                    help="list the threads that are behind according to the lists already saved; no requests")
    rp = sub.add_parser("report", help="coverage and gaps of the archive (no requests)")
    rp.add_argument("--json", action="store_true", help="machine-readable output")
    ch = sub.add_parser("characters", help="characters seen in the saved threads against the cast page "
                                           "(names of deleted characters included; no requests)")
    ch.add_argument("--json", action="store_true", help="machine-readable output")
    z = sub.add_parser("reset", help="restart one kind (marks entries superseded; deletes nothing)")
    z.add_argument("--kind", required=True, help="the kind of page to forget (for example thread-page); saved files are "
                   "kept, the pages are fetched again by the next run")
    return p


def _config(a):
    """Account-level config. The game is chosen separately (id, name or menu)."""
    over = {"data_dir": a.data_dir, "cookie_file": a.cookie_file, "delay": a.delay,
            "game_name": a.game_name}
    return config.from_env(None, **over)


def make_client(cfg, log=print):
    """Client from the cookie file, or None after explaining what is missing."""
    if not cfg.cookie_file.exists():
        log(f"missing cookie file {cfg.cookie_file}\nCreate it with: rpol-scrape login")
        return None
    try:
        jar = cookies.parse(cfg.cookie_file.read_text())
        cookies.header_for(jar)  # checks uid and read are present
    except KeyError as e:
        log(str(e).strip("'\""))
        return None
    return Client(cfg, {n: jar[n] for n in cookies.SENT})


def load_games(cfg, *, refresh=False, allow_fetch=True, log=print):
    """Game list from the saved home page; fetches the home page (1 request) when needed."""
    body = None if refresh else games.saved_home(cfg.raw_root)
    if body is None:
        if not allow_fetch:
            log("no saved home page yet: run `rpol-scrape games` first (1 request)")
            return None
        client = make_client(cfg, log)
        if client is None:
            return None
        opts = runner.RunOptions(max_requests=1, kinds=["account-home"],
                                 refetch="account-home" if refresh else None)
        res = runner.run(cfg, client, opts, log=log)
        if res.exit_code:
            return None
        body = games.saved_home(cfg.raw_root)
    return games.parse_games(body) if body else None


def choose_game(cfg, query, *, allow_fetch=True, log=print, ask=input, tty=None):
    """Set cfg.game from an id, a name, or a numbered menu. Returns False if no game was chosen."""
    tty = sys.stdin.isatty() if tty is None else tty
    query = (query or os.environ.get("RPOL_GAME", "")).strip()
    if query.isdigit():
        cfg.game = query
        return True
    found = load_games(cfg, allow_fetch=allow_fetch, log=log)
    if not found:
        return False
    if query:
        hits = games.find(query, found)
        if not hits:
            log(f"no game matches {query!r}. Try `rpol-scrape games` (add --refresh if it is new).")
            return False
        if len(hits) > 1:
            log(f"{query!r} matches {len(hits)} games; use the id or a longer name:")
            for g in hits:
                log("  " + games.describe(g))
            return False
        pick = hits[0]
    else:
        if not tty:
            log("no game chosen: pass --game <id or name> (see `rpol-scrape games`)")
            return False
        for i, g in enumerate(found, 1):
            log(f"{i:3d}  {g.name}" + ("  (deleted)" if g.deleted else "") + f"   [{g.gi}]")
        n = ask("Game number (or q): ").strip()
        if not n.isdigit() or not 1 <= int(n) <= len(found):
            return False
        pick = found[int(n) - 1]
    cfg.game = pick.gi
    log(f"game {pick.gi}: {pick.name}")
    return True


def cmd_run(cfg, a, log=print) -> int:
    opts = runner.RunOptions(
        max_requests=a.max_requests, kinds=a.kinds.split(",") if a.kinds else None,
        stop_after=a.stop_after, dry_run=a.dry_run, refetch=a.refetch, retry_failed=a.retry_failed,
        supporting=a.supporting, images=a.images)
    if a.thread or a.all_threads:
        stores = runner.open_stores(cfg)
        threads, _ = inventory.build(stores)
        opts.threads = {(t.scope, t.ti): t for t in threads}
    if a.all_threads:
        if not threads:
            log("no list pages saved yet: run `rpol-scrape run` first")
            return runner.EXIT_CONFIG
        opts.extra = [t for sc in (("public", "private") if a.scope == "both" else (a.scope,))
                      for t in plan.all_thread_tasks(cfg, threads, stores[layout.GAME], sc, a.mode,
                                                     retry_failed=a.retry_failed)]
        opts.kinds = opts.kinds or ["thread-page"]
    elif a.thread:
        if a.scope == "both":
            log("--scope both goes with --all-threads; give --thread a public or private scope")
            return runner.EXIT_CONFIG
        tasks, missing = plan.thread_tasks(cfg, threads, [x.strip() for x in a.thread.split(",") if x.strip()],
                                           a.scope, a.mode)
        if missing:
            log(f"not in the {a.scope} inventory: {', '.join(missing)} "
                "(run the list pages first, and check `rpol-scrape inventory`)")
            return runner.EXIT_CONFIG
        opts.extra = tasks
        opts.kinds = opts.kinds or ["thread-page"]
    client = None
    if not a.dry_run:
        client = make_client(cfg, log)
        if client is None:
            return runner.EXIT_CONFIG
    res = runner.run(cfg, client, opts, log=log)
    log(f"{res.requests} requests, {res.saved} saved, {res.failed} failed; stopped: {res.reason}")
    return res.exit_code


def cmd_games(cfg, a, log=print) -> int:
    found = load_games(cfg, refresh=a.refresh, log=log)
    if found is None:
        return runner.EXIT_CONFIG
    for g in found:
        log(games.describe(g))
    log(f"{len(found)} games. Use: rpol-scrape --game <id or name> run --dry-run")
    return 0


def cmd_login(cfg, a, log=print) -> int:
    try:
        chrome = None
        if a.profile:
            chrome = (login.find_chrome()[0], Path(a.profile).expanduser())
        return login.login(cfg, port=a.port, chrome=chrome, close=a.close, log=log)
    except login.LoginError as e:
        log(str(e))
        return runner.EXIT_CONFIG


def cmd_status(cfg, log=print) -> int:
    stores = runner.open_stores(cfg)
    threads, _ = inventory.build(stores)
    extra = [t for sc in ("public", "private")
             for t in plan.all_thread_tasks(cfg, threads, stores[layout.GAME], sc)]
    frontier = plan.build_frontier(cfg, stores, extra=extra, supporting=True, images=True)
    pending = runner.count_by_kind(frontier)
    done, failed, size, last = {}, {}, 0, ""
    for st in stores.values():
        if not st:
            continue
        for e in st.latest().values():
            k = e["kind"]
            if plan.is_done(e):
                done[k] = done.get(k, 0) + 1
                size += e.get("bytes", 0)
            elif plan.is_failed(e):
                failed[k] = failed.get(k, 0) + 1
            last = max(last, e.get("fetched", ""))
    kinds = sorted(set(done) | set(failed) | set(pending))
    log(f"{'kind':16s} {'done':>6s} {'pending':>8s} {'failed':>7s}")
    for k in kinds:
        log(f"{k:16s} {done.get(k, 0):6d} {pending.get(k, 0):8d} {failed.get(k, 0):7d}")
    gd = store.find_game_dir(cfg.raw_root, cfg.game)
    log(f"game folder: {gd.name if gd else '(not created yet)'}; stored {size} bytes; last fetch: {last or 'never'}")
    gst = stores[layout.GAME]
    if gst is not None:
        inv = {(t.scope, t.ti): t for t in threads}
        todo = []
        for scope, ti in thread.saved_threads(gst):
            t = inv.get((scope, ti))
            lines = thread.check_thread(thread.saved_pages(gst, scope, ti),
                                        None if t is None or t.replies is None else t.replies + 1)
            todo += [f"{scope} thread {ti}: {x[7:]}" for x in lines if x.startswith("CHECK")]
        saved = thread.saved_threads(gst)
        per = ", ".join(f"{sc} {len([1 for s_, _ in saved if s_ == sc])} of {len([t for t in threads if t.scope == sc])}"
                        for sc in ("public", "private"))
        log(f"threads saved: {per}; {len(todo)} consistency item(s) to look at" + ("" if not todo else ":"))
        for line in todo[:50]:
            log("  CHECK: " + line)
        if len(todo) > 50:
            log(f"  ... {len(todo) - 50} more (see `rpol-scrape check`)")
    if gst is not None:
        from . import sources
        sm = sources.summary(cfg, gst, threads)
        log(f"post sources: {sm['ok']} collected, {sm['none']} not obtainable (noted), {sm['no-source']} without text; "
            f"{sm['to_request']} still to request; {sm['files']} thread file(s)")
    lost = [k for st in stores.values() if st for k in st.missing_files()]
    if lost:
        log(f"{len(lost)} saved file(s) are missing from disk; the next run fetches again those still wanted")
    bad = [e["url"] for st in stores.values() if st for e in st.entries() if safety.forbidden(e["url"])]
    log(f"forbidden URLs (delete, download, logout, markread) in the manifests: {len(bad)}")
    for u in bad[:10]:
        log("  " + u)
    if cfg.stop_file.exists():
        log(f"STOP file present: {cfg.stop_file}")
    return 0


def cmd_inventory(cfg, a, log=print) -> int:
    threads, checks = inventory.build(runner.open_stores(cfg))
    if a.scope:
        threads = [t for t in threads if t.scope == a.scope]
    if a.json:
        log(json.dumps([t.as_dict() for t in threads], ensure_ascii=False, indent=1))
        return 0
    if not threads:
        log("no list pages saved yet: run `rpol-scrape run` first")
        return 0
    log(f"{'scope':7s} {'ti':>6s} {'pg':>2s} {'grp':3s} {'replies':>7s} {'state':13s} {'last reply':24s} title")
    for t in threads:
        state = ("notice " if t.notice else "") + ("closed" if t.closed else "open")
        log(f"{t.scope:7s} {t.ti:>6s} {t.page:>2d} {t.group:3s} {'' if t.replies is None else t.replies:>7} "
            f"{state:13.13s} {(t.last_reply or t.posted)[:24]:24s} {t.title[:60]}")
    for scope in ("public", "private"):
        rows = [t for t in threads if t.scope == scope]
        if rows:
            log(f"{scope}: {len(rows)} threads, {sum(t.notice for t in rows)} notices, "
                f"{sum(t.closed for t in rows)} closed, {sum(t.replies or 0 for t in rows)} replies; "
                f"pages saved {sorted(checks.get(scope, {}).get('pages', []))}")
    for p in inventory.problems(threads, checks):
        log("CHECK: " + p)
    return 0


def cmd_check(cfg, a, log=print) -> int:
    stores = runner.open_stores(cfg)
    st = stores[layout.GAME]
    if st is None:
        log("no game folder yet: nothing to check")
        return 0
    inv = {(t.scope, t.ti): t for t in inventory.build(stores)[0]}
    wanted = [(a.scope, a.thread)] if a.thread else thread.saved_threads(st)
    if not wanted:
        log("no saved thread pages yet: run with --thread first")
        return 0
    bad = 0
    for scope, ti in wanted:
        pages = thread.saved_pages(st, scope, ti)
        t = inv.get((scope, ti))
        log(f"{scope} thread {ti}" + (f": {t.title}" if t else " (not in the inventory)"))
        for note in thread.unusable_notes(st, scope, ti):
            log(f"  note: show=all set aside ({note[len(thread.UNUSABLE) + 2:]}); the paged copy is used")
        for line in thread.check_thread(pages, None if t is None or t.replies is None else t.replies + 1):
            log("  " + line)
            bad += line.startswith("CHECK")
    log(f"{len(wanted)} thread(s) checked, {bad} item(s) to look at")
    return 0


def cmd_images(cfg, log=print) -> int:
    """The images the saved pages refer to, by host, with how many are fetched. No requests.
    Site furniture (same-site /images/ and the like) is left out; so is anything that may not be fetched."""
    from collections import Counter
    from urllib.parse import urlparse
    stores = runner.open_stores(cfg)
    st = stores[layout.GAME]
    if st is None:
        log("no game folder yet")
        return 0
    latest = st.latest()
    urls = {}
    for e in latest.values():
        if e["kind"] != "image" and plan.is_done(e) and e.get("file") and not e["file"].startswith("images/"):
            for t in discover.image_tasks(st.read_file(e["file"]), e["url"], cfg):
                urls.setdefault(t.url, t.key)
    by_host = Counter(urlparse(u).hostname for u in urls)
    done = sum(plan.is_done(latest.get(k)) for k in urls.values())
    failed = sum(plan.is_failed(latest.get(k)) for k in urls.values())
    for host, n in by_host.most_common():
        log(f"{n:6d}  {host}")
    log(f"{len(urls)} image address(es) on {len(by_host)} host(s): {done} fetched, {failed} failed, "
        f"{len(urls) - done - failed} to fetch (run --images)")
    return 0


def cmd_relabel(cfg, a, log=print) -> int:
    """Files are named `character-<kind>-<ci>-<name>`; the name is only a label. Early runs could
    label a file with a link word ("info") or leave it blank, so this renames saved files to the
    best name any saved page offers for that character. The manifest is updated to match."""
    stores = runner.open_stores(cfg)
    st = stores[layout.GAME]
    if st is None:
        log("no game folder yet")
        return 0
    children = []
    for s_ in stores.values():
        for e in (s_.latest().values() if s_ else []):
            if plan.is_done(e) and e.get("file"):
                children += discover.discover(e["kind"], s_.read_file(e["file"]), e["url"], cfg)
    names = {}
    plan.note_names(names, children)
    n = 0
    for e in list(st.latest().values()):
        if e["kind"] not in plan.CHARACTER_KINDS or not plan.is_done(e) or not e.get("file"):
            continue
        name = names.get(e["ids"]["ci"])
        label = Path(e["file"]).stem[len(f"{e['kind']}-{e['ids']['ci']}-"):]
        if not name and label not in discover.GENERIC:
            continue  # nothing better is known, and the current label is not a link word
        want = (f"pages/{e['kind']}-{e['ids']['ci']}-{store.slug(name)}.html" if name
                else f"pages/{e['kind']}-{e['ids']['ci']}.html")
        if want == e["file"]:
            continue
        src, dst = st.base / e["file"], st.base / want
        if dst.exists() or not src.exists():
            log(f"skipped {e['file']}: target exists or source missing")
            continue
        log(f"{e['file']}  ->  {want}")
        n += 1
        if a.apply:
            src.rename(dst)
            st.append({**e, "file": want})
    log(f"{n} file(s) " + ("renamed" if a.apply else "to rename (run again with --apply)"))
    return 0


def cmd_sources(cfg, a, log=print) -> int:
    from . import sources
    stores = runner.open_stores(cfg)
    st = stores[layout.GAME]
    if st is None:
        log("no game folder yet")
        return runner.EXIT_CONFIG
    threads, _ = inventory.build(stores)
    opts = sources.Options(max_requests=a.max_requests, dry_run=a.dry_run, retry_failed=a.retry_failed,
                           threads=[x.strip() for x in a.thread.split(",")] if a.thread else None,
                           scopes=("public", "private") if a.scope == "both" else (a.scope,))
    client = None
    if not a.dry_run:
        client = make_client(cfg, log)
        if client is None:
            return runner.EXIT_CONFIG
    res = sources.run(cfg, client, st, threads, opts, log=log)
    log(f"{res.requests} requests, {res.saved} sources saved, {res.no_source} without text, "
        f"{res.none_recorded} noted as not obtainable, {res.failed} failed; stopped: {res.reason}")
    return res.exit_code


def cmd_update(cfg, a, log=print) -> int:
    from . import update
    stores = runner.open_stores(cfg)
    if stores[layout.GAME] is None:
        log("no game folder yet: run `rpol-scrape run` first")
        return runner.EXIT_CONFIG
    scopes = ("public", "private") if a.scope == "both" else (a.scope,)
    if a.dry_run:
        threads, _ = inventory.build(stores)
        tasks, counts = update.refresh_tasks(cfg, threads, stores[layout.GAME], scopes)
        log(f"per the saved lists: {counts['new']} new thread(s), {counts['behind']} behind, "
            f"{counts['current']} current; {len(tasks)} page request(s) "
            f"(plus {0 if a.no_lists else len(update.list_keys(cfg, stores[layout.GAME]))} list page(s))")
        return 0
    client = make_client(cfg, log)
    if client is None:
        return runner.EXIT_CONFIG
    budget, total, code = a.max_requests, 0, 0

    def go(opts, what):
        nonlocal budget, total, code
        opts.max_requests = budget
        res = runner.run(cfg, client, opts, log=log)
        budget -= res.requests
        total += res.requests
        log(f"{what}: {res.requests} request(s), {res.saved} saved, {res.failed} failed; {res.reason}")
        code = res.exit_code
        return res.reason == "done" and not code

    ok = True
    if not a.no_lists:
        ok = go(runner.RunOptions(kinds=list(update.LIST_KINDS),
                                  refetch_keys=update.list_keys(cfg, stores[layout.GAME])), "thread lists")
    if ok:
        stores = runner.open_stores(cfg)
        threads, _ = inventory.build(stores)
        tasks, counts = update.refresh_tasks(cfg, threads, stores[layout.GAME], scopes)
        log(f"{counts['new']} new thread(s), {counts['behind']} behind, {counts['current']} current")
        ok = go(runner.RunOptions(kinds=["thread-page"], extra=tasks, refetch_keys={t.key for t in tasks},
                                  threads={(t.scope, t.ti): t for t in threads}), "threads")
    if ok and (a.supporting or a.images):
        ok = go(runner.RunOptions(supporting=a.supporting, images=a.images,
                                  refetch_keys=update.support_keys(cfg) if a.supporting else set()), "supporting")
    log(f"{total} requests in all; " + ("up to date as far as the lists show. Run `sources` for new posts."
                                       if ok else "stopped early; run `update --no-lists` to continue"))
    return code


def cmd_report(cfg, a, log=print) -> int:
    from . import report
    stores = runner.open_stores(cfg)
    if stores[layout.GAME] is None:
        log("no game folder yet")
        return runner.EXIT_CONFIG
    data = report.build(cfg, stores)
    for line in ([json.dumps(data, ensure_ascii=False, indent=1)] if a.json else report.lines(data)):
        log(line)
    return 0


def cmd_characters(cfg, a, log=print) -> int:
    from . import characters
    st = runner.open_stores(cfg)[layout.GAME]
    if st is None:
        log("no game folder yet")
        return 0
    chars, anonymous = characters.build(st, cfg)
    if a.json:
        log(json.dumps({"characters": [c.as_dict() for c in chars], "posts_without_character_id": dict(anonymous)},
                       ensure_ascii=False, indent=1))
        return 0
    log(f"{'ci':>7s} {'status':8s} {'posts':>6s} {'threads':>7s}  name")
    for c in chars:
        extra = f"  (also: {', '.join(n for n in c.names if n != c.name)})" if len(c.names) > 1 else ""
        log(f"{c.ci:>7s} {c.status:8s} {c.posts:6d} {len(c.threads):7d}  {c.name or '(no name seen)'}{extra}")
    log(f"{len(chars)} characters; {sum(c.status == 'deleted' for c in chars)} deleted (in threads, not in the cast); "
        f"{sum(anonymous.values())} post(s) with no character id")
    if anonymous:
        log("names on posts with no character id (not in the cast, no portrait link): "
            + ", ".join(f"{n} x{k}" for n, k in anonymous.most_common(15)))
    return 0


def cmd_reset(cfg, a, log=print) -> int:
    n = 0
    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    for st in runner.open_stores(cfg).values():
        if not st:
            continue
        for e in list(st.latest().values()):
            if e["kind"] == a.kind and e.get("status") != plan.SUPERSEDED:
                st.append({"key": e["key"], "url": e["url"], "kind": e["kind"], "ids": e.get("ids", {}),
                           "status": plan.SUPERSEDED, "fetched": stamp})
                n += 1
    log(f"marked {n} {a.kind} entries superseded (no files deleted)")
    return 0


def main(argv=None) -> int:
    a = _parser().parse_args(argv)
    try:
        cfg = _config(a)
    except config.ConfigError as e:
        print(e, file=sys.stderr)
        return runner.EXIT_CONFIG
    if a.cmd == "login":
        return cmd_login(cfg, a)
    if a.cmd == "games":
        return cmd_games(cfg, a)
    dry = a.cmd == "run" and a.dry_run
    if not choose_game(cfg, a.game, allow_fetch=not dry):
        return runner.EXIT_CONFIG
    if a.cmd == "run":
        return cmd_run(cfg, a)
    if a.cmd == "status":
        return cmd_status(cfg)
    if a.cmd == "inventory":
        return cmd_inventory(cfg, a)
    if a.cmd == "check":
        return cmd_check(cfg, a)
    if a.cmd == "sources":
        return cmd_sources(cfg, a)
    if a.cmd == "update":
        return cmd_update(cfg, a)
    if a.cmd == "report":
        return cmd_report(cfg, a)
    if a.cmd == "characters":
        return cmd_characters(cfg, a)
    if a.cmd == "relabel":
        return cmd_relabel(cfg, a)
    if a.cmd == "images":
        return cmd_images(cfg)
    return cmd_reset(cfg, a)


if __name__ == "__main__":
    sys.exit(main())
