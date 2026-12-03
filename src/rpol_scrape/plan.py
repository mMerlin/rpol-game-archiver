"""Frontier: what is still to do, derived from seeds plus saved pages. No queue file."""
from urllib.parse import urlencode

from . import discover, layout
from .tasks import Task, make_task  # noqa: F401  (re-exported)

SUPERSEDED = "superseded"


def support_seeds(cfg) -> list[Task]:
    """The supporting pages that have a fixed address (M5); the rest are found from them."""
    base = cfg.base_url.rstrip("/")
    gi = cfg.game
    return [make_task("game-info", f"{base}/gameinfo.php?gi={gi}"),
            make_task("cast", f"{base}/gameinfo.php?action=cast&gi={gi}"),
            make_task("my-character", f"{base}/usermodules/profile.cgi?gi={gi}"),
            make_task("dice-roller", f"{base}/usermodules/diceroller.cgi?gi={gi}"),
            make_task("scratchpad", f"{base}/usermodules/profile.cgi?action=spad&gi={gi}")]


def seed_tasks(cfg) -> list[Task]:
    base = cfg.base_url.rstrip("/")
    tasks = [make_task("account-home", base + "/")]
    if cfg.game:
        tasks.append(make_task("public-list", f"{base}/game.php?gi={cfg.game}", page=1))
        tasks.append(make_task("private-list", f"{base}/private.cgi?gi={cfg.game}", page=1))
    return tasks


def thread_url(cfg, t, page: int | None) -> str:
    """URL of one thread page (`page=None` is the whole-thread view), built like the site's own links."""
    q = [("gi", cfg.game)]
    if t.scope == "private":
        q.append(("priv", "1"))
    q.append(("ti", t.ti))
    if t.scope == "private":
        q.append(("ci", t.ci))
    q.append(("date", t.date))
    q += [("msgpage", ""), ("show", "all")] if page is None else [("msgpage", str(page))]
    return cfg.base_url.rstrip("/") + "/display.cgi?" + urlencode(q)


def freshness(t) -> dict:
    """What the thread list said about a thread: recorded with each fetched page, so a later list shows
    whether the thread has changed since (see update.py)."""
    out = {}
    if getattr(t, "replies", None) is not None:
        out["expect"] = t.replies + 1  # the list's count, a hint for checks
        out["last"] = f"{t.last_reply or t.posted}|{t.last_by}"
    return out


def _thread_task(cfg, t, mode):
    ids = {"ti": t.ti, "scope": t.scope, "title": t.title, "mode": mode, **freshness(t)}
    if mode == "all":
        return make_task("thread-page", thread_url(cfg, t, None), **ids)
    return make_task("thread-page", thread_url(cfg, t, 1), page=1, **ids)


def paged_fallback(cfg, t):
    """Page 1 of the paged view; the other pages follow by discovery."""
    return _thread_task(cfg, t, "paged")


def all_unusable(entry, expect) -> bool:
    """Did the whole-thread request for this thread fail in a way that calls for paging?"""
    if not entry:
        return False
    if (entry.get("note") or "").startswith("unusable"):
        return True
    return is_failed(entry) and expect is not None and expect >= 900


def thread_tasks(cfg, threads, tis, scope="public", mode="all"):
    """Tasks for the chosen thread ids. Returns (tasks, ids not found in the inventory)."""
    by_id = {t.ti: t for t in threads if t.scope == scope}
    tasks, missing = [], []
    for ti in tis:
        t = by_id.get(ti)
        if t is None:
            missing.append(ti)
            continue
        tasks.append(_thread_task(cfg, t, mode))
    return tasks, missing


def all_thread_tasks(cfg, threads, game_store, scope="public", mode="all", retry_failed=False):
    """One task per thread in the inventory. A thread whose whole-thread view proved unusable
    gets its paged tasks instead (derived from the manifest, so a restart makes the same choice)."""
    latest = game_store.latest() if game_store else {}
    out = []
    for t in threads:
        if t.scope != scope:
            continue
        task = _thread_task(cfg, t, mode)
        entry = latest.get(task.key)
        if mode == "all" and all_unusable(entry, task.ids.get("expect")) \
                and not (retry_failed and is_failed(entry)):
            task = _thread_task(cfg, t, "paged")
        out.append(task)
    return out


def is_done(entry) -> bool:
    return bool(entry) and entry.get("status") == 200


def is_failed(entry) -> bool:
    return bool(entry) and entry.get("status") not in (200, SUPERSEDED)


def matches(task: Task, refetch: str | None, keys=()) -> bool:
    if task.key in keys:
        return True
    if not refetch:
        return False
    return refetch == task.kind or refetch == task.url or refetch == task.key


def is_pending(task: Task, entry, *, retry_failed=False, refetch=None, refetch_keys=()) -> bool:
    if matches(task, refetch, refetch_keys):
        return True
    if entry is None or entry.get("status") == SUPERSEDED:
        return True
    return is_failed(entry) and retry_failed


CHARACTER_KINDS = ("character-desc", "character-info")


def note_names(names: dict, tasks) -> None:
    """Remember the first label seen for each character id (from any page or kind)."""
    for t in tasks:
        if t.kind in CHARACTER_KINDS and t.ids.get("title"):
            names.setdefault(t.ids["ci"], t.ids["title"])


def apply_names(names: dict, tasks) -> None:
    """Give every task for a character the one remembered label, so desc and info files agree."""
    for t in tasks:
        if t.kind in CHARACTER_KINDS and t.ids["ci"] in names:
            t.ids["title"] = names[t.ids["ci"]]


def build_frontier(cfg, stores: dict, *, retry_failed=False, refetch=None, extra=(), supporting=False,
                   images=False, refetch_keys=()) -> list[Task]:
    """`stores` maps scope -> Store (or None when the game folder does not exist yet)."""
    latest = {s: (st.latest() if st else {}) for s, st in stores.items()}
    tasks, seen = [], set()

    def add(t):
        if (layout.scope(t.kind), t.key) not in seen:
            seen.add((layout.scope(t.kind), t.key))
            tasks.append(t)

    for t in list(seed_tasks(cfg)) + (support_seeds(cfg) if supporting and cfg.game else []) + list(extra):
        add(t)
    children = []
    for scope, st in stores.items():
        if not st:
            continue
        for entry in latest[scope].values():  # discovery reads saved files
            if is_done(entry) and entry.get("file"):
                body = st.read_file(entry["file"])
                for child in discover.discover(entry["kind"], body, entry["url"], cfg):
                    if supporting or child.kind not in discover.SUPPORT_KINDS:
                        children.append(child)
    if images:  # every image the saved pages refer to (the page files are text; saved images are skipped)
        for scope, st in stores.items():
            for entry in (latest[scope].values() if st else []):
                if is_done(entry) and entry.get("file") and entry["kind"] != "image" \
                        and not entry["file"].startswith("images/"):
                    children.extend(discover.image_tasks(st.read_file(entry["file"]), entry["url"], cfg))
    names = {}
    note_names(names, children)
    apply_names(names, children)
    for child in children:
        add(child)
    out = []
    for t in tasks:
        entry = latest.get(layout.scope(t.kind), {}).get(t.key)
        if is_pending(t, entry, retry_failed=retry_failed, refetch=refetch, refetch_keys=refetch_keys):
            out.append(t)
    return out
