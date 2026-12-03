"""The run loop: pace, fetch, save, discover, stop cleanly."""
from dataclasses import dataclass, field
from datetime import datetime, timezone

from . import discover, layout, plan, safety, store, thread
from .client import LoginExpired, RateLimited

POPUP_KINDS = ("rolls",)  # pages shown in a popup window: no site menu, so no logout link
EXIT_OK, EXIT_CONFIG, EXIT_LOGIN, EXIT_RATE, EXIT_FAILURES = 0, 2, 3, 4, 5


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class RunOptions:
    max_requests: int = 10
    kinds: list | None = None
    stop_after: str | None = None
    dry_run: bool = False
    refetch: str | None = None
    retry_failed: bool = False
    extra: list = field(default_factory=list)  # additional tasks, such as chosen threads
    images: bool = False  # also fetch the images the saved pages refer to (any public host)
    supporting: bool = False  # also fetch the supporting pages (cast, characters, map, rolls, ...)
    threads: dict = field(default_factory=dict)  # (scope, ti) -> inventory Thread, for the paging fallback
    refetch_keys: set = field(default_factory=set)  # page keys to fetch again although saved (update)


@dataclass
class RunResult:
    requests: int = 0
    saved: int = 0
    failed: int = 0
    reason: str = "done"
    exit_code: int = EXIT_OK
    pending_by_kind: dict = field(default_factory=dict)


def open_stores(cfg) -> dict:
    game_dir = store.find_game_dir(cfg.raw_root, cfg.game)
    return {layout.ACCOUNT: store.Store(cfg.raw_root / "_account"),
            layout.GAME: store.Store(game_dir) if game_dir else None}


def count_by_kind(tasks) -> dict:
    out = {}
    for t in tasks:
        out[t.kind] = out.get(t.kind, 0) + 1
    return out


def run(cfg, client, opts: RunOptions, log=print, now=utcnow) -> RunResult:
    res = RunResult()
    stores = open_stores(cfg)
    queue = plan.build_frontier(cfg, stores, retry_failed=opts.retry_failed, refetch=opts.refetch,
                                extra=opts.extra, supporting=opts.supporting, images=opts.images,
                                refetch_keys=opts.refetch_keys)
    if opts.kinds:
        queue = [t for t in queue if t.kind in opts.kinds]
    res.pending_by_kind = count_by_kind(queue)
    if opts.dry_run:
        log(f"dry run: {len(queue)} pending " + (str(res.pending_by_kind) or ""))
        for t in queue[:5]:
            log(f"  {t.kind}: {t.url}")
        return res
    if cfg.stop_file.exists():
        res.reason = "stop-file"
        log(f"{cfg.stop_file} exists; remove it to run")
        return res

    deferred = []
    if stores[layout.GAME] is None:
        # the game page creates (and names) the game folder, so everything else for the game waits for it
        deferred = [t for t in queue if t.kind != "public-list" and layout.scope(t.kind) == layout.GAME]
        queue = [t for t in queue if t not in deferred]
        if deferred and not any(t.kind == "public-list" for t in queue):
            log("game folder not created yet: fetch the game page first (kind public-list)")
    seen = {(layout.scope(t.kind), t.key) for t in queue} | {(layout.scope(t.kind), t.key) for t in deferred}
    names = {}
    plan.note_names(names, queue)
    done = {(sc, k) for sc, st in stores.items() if st for k, e in st.latest().items() if plan.is_done(e)}
    consecutive = 0
    while queue:
        if cfg.stop_file.exists():
            res.reason = "stop-file"
            break
        if res.requests >= opts.max_requests:
            res.reason = "max-requests"
            break
        task = queue.pop(0)
        scope = layout.scope(task.kind)
        try:
            result = (client.fetch_image(task.url) if task.kind == "image"
                      else client.fetch(task.url, popup=True) if task.kind in POPUP_KINDS
                      else client.fetch(task.url))
        except LoginExpired:
            res.reason, res.exit_code = "login-expired", EXIT_LOGIN
            log(f"login check failed for {task.kind} {task.url}: the response had no logged-in marker. "
                "If other pages still work, this page type may simply have no site menu. "
                "Otherwise refresh the cookie file and run again. Nothing was saved for that page.")
            return res
        except RateLimited:
            res.reason, res.exit_code = "rate-limited", EXIT_RATE
            log("HTTP 429 persisted after back-off; stopping.")
            return res
        res.requests += 1
        stamp = now().strftime("%Y%m%dT%H%M%SZ")
        fetched = now().isoformat(timespec="seconds")

        if result.status != 200 and _is_all(task):
            _fall_back(cfg, opts, task, f"http {result.status}", queue, seen, log,
                       only_if=(task.ids.get("expect") or 0) >= thread.FALLBACK_MIN)
        if result.status != 200:
            res.failed += 1
            if task.kind != "image":  # dead image links are common and say nothing about the session
                consecutive += 1
            if stores[scope] is not None:  # no game folder yet: log only, it stays pending
                stores[scope].record(task, result.status, fetched, note=result.error)
            log(f"failed ({result.status}) {task.kind} {task.url}")
            if task.kind != "image" and consecutive >= cfg.max_consecutive_failures:
                res.reason, res.exit_code = "too-many-failures", EXIT_FAILURES
                log(f"{consecutive} failures in a row; stopping.")
                return res
            continue
        consecutive = 0

        title = None
        if task.kind == "public-list" and stores[scope] is None:  # the game page names the folder
            title = cfg.game_name or discover.parse_game_name(result.body)
            gdir = store.create_game_dir(cfg.raw_root, cfg.game, title)
            stores[scope] = store.Store(gdir)
            _write_game_json(cfg, gdir, title)
            queue.extend(deferred)
            deferred = []
        st = stores[scope]
        rel, note = layout.relpath(task, stamp, st.base), None
        if _is_all(task):
            why = thread.unusable_reason(thread.parse_page(result.body), task.ids.get("expect"))
            if why:  # keep the response as evidence, but not as the thread's content
                rel, note = rel.replace("/all.html", "/all-unusable.html"), f"{thread.UNUSABLE}: {why}"
                _fall_back(cfg, opts, task, why, queue, seen, log)
        st.record(task, 200, fetched, relpath=rel, body=result.body, title=title, stamp=stamp,
                  elapsed=result.elapsed, note=note)
        res.saved += 1
        done.add((scope, task.key))
        log(f"[{res.requests}/{res.requests + len(queue)}] saved {task.kind} {task.url}")

        kids = discover.discover(task.kind, result.body, task.url, cfg) if task.kind != "image" else []
        if opts.images and task.kind != "image":
            kids += discover.image_tasks(result.body, task.url, cfg)
        plan.note_names(names, kids)
        plan.apply_names(names, kids)
        plan.apply_names(names, queue)  # a better label may now be known for tasks already queued
        for child in kids:
            ck = (layout.scope(child.kind), child.key)
            if not (safety.is_allowed_image if child.kind == "image" else safety.is_allowed)(child.url, cfg.base_url):
                log(f"skipped link outside the allowlist: {child.url}")
                continue
            if child.kind in discover.SUPPORT_KINDS and not opts.supporting:
                continue
            if child.kind == "image" and not opts.images:
                continue
            if ck in done and not plan.matches(child, opts.refetch, opts.refetch_keys):
                continue  # saved already: a page found again is not fetched again
            if ck not in seen and (not opts.kinds or child.kind in opts.kinds):
                seen.add(ck)
                queue.append(child)
        _order_thread_pages(queue)
        if opts.stop_after and task.kind == opts.stop_after \
                and not any(t.kind == opts.stop_after for t in queue):
            res.reason = "stop-after"
            break
    res.pending_by_kind = count_by_kind(queue)
    return res


def _order_thread_pages(queue) -> None:
    """Keep the pages of a thread in page order, and finish one thread before the next.

    Discovery adds whatever the page bar links to (next, last, nearby pages), so they arrive
    out of order. The thread-page tasks are sorted among themselves, by the order their threads
    first appear and then by page number, in the same queue slots."""
    slots = [i for i, t in enumerate(queue) if t.kind == "thread-page"]
    rank = {}
    for i in slots:
        rank.setdefault((queue[i].ids.get("scope"), queue[i].ids.get("ti")), len(rank))
    ordered = sorted((queue[i] for i in slots),
                     key=lambda t: (rank[(t.ids.get("scope"), t.ids.get("ti"))], t.ids.get("page") or 0))
    for i, t in zip(slots, ordered):
        queue[i] = t


def _is_all(task) -> bool:
    return task.kind == "thread-page" and task.ids.get("mode") == "all"


def _fall_back(cfg, opts, task, why, queue, seen, log, only_if=True):
    """The whole-thread view did not work: queue the paged view of the same thread."""
    t = opts.threads.get((task.ids.get("scope"), task.ids.get("ti")))
    if t is None or not only_if:
        return
    new = plan.paged_fallback(cfg, t)
    ck = (layout.scope(new.kind), new.key)
    log(f"thread {t.ti}: show=all unusable ({why}); falling back to paged")
    if ck not in seen:
        seen.add(ck)
        queue.insert(0, new)


def _write_game_json(cfg, gdir, name):
    import json
    (gdir / "game.json").write_text(
        json.dumps({"gi": cfg.game, "name": name,
                    "name_source": "override" if cfg.game_name else "page title"},
                   ensure_ascii=False, indent=1) + "\n", encoding="utf8")
