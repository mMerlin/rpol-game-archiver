"""Update (M7): bring a finished archive up to date with the fewest requests.

1. Fetch the thread lists again (a few requests).
2. Compare each saved thread page with what the list now says about its thread (reply count and last
   reply, which every fetched page records). Fetch again only the pages that are behind, plus the
   threads that are new. Paging shifts every page boundary when a post is added, so for a thread kept
   page by page every page is behind, not only the last. A whole-thread copy is one page.
3. Optionally the fixed supporting pages again (they can change), and anything new they point to.

Nothing is stored about the update itself: "behind" is derived from the manifest each time, so a run
that stops (request limit, STOP file, failure) is continued by running the command again. Posts
that were only edited are not noticed, because the list does not change when a post is edited."""
from . import plan, thread
from .tasks import make_task

LIST_KINDS = ("public-list", "private-list")


def _differs(ids: dict, t) -> bool:
    cur = plan.freshness(t)
    return any(k in ids and ids[k] != v for k, v in cur.items())


def thread_state(cfg, t, entries: list):
    """('new' | 'current' | 'behind', tasks to fetch again) for one thread, from its saved page entries."""
    if not entries:
        return "new", []
    tasks = []
    paged = sorted((e for e in entries if e.get("ids", {}).get("mode") == "paged"),
                   key=lambda e: e["ids"].get("page") or 0)
    for e in entries:
        if e.get("ids", {}).get("mode") == "all" and _differs(e["ids"], t):
            tasks.append(plan._thread_task(cfg, t, "all"))
    if paged:
        first = next((e for e in paged if e["ids"].get("page") == 1), None)
        # page 1 is fetched first, so a page saved before it is still from the old state
        behind = paged if first is None or _differs(first["ids"], t) else \
            [e for e in paged if e.get("fetched", "") < first.get("fetched", "")]
        for e in behind:
            page = e["ids"].get("page") or 1
            tasks.append(plan._thread_task(cfg, t, "paged") if page == 1 else make_task(
                "thread-page", plan.thread_url(cfg, t, page), ti=t.ti, scope=t.scope, title=t.title,
                mode="paged", page=page, **plan.freshness(t)))
    return ("behind" if tasks else "current"), tasks


def saved_entries(store) -> dict:
    """(scope, ti) -> the usable saved thread-page entries."""
    out = {}
    for e in store.latest().values():
        ids = e.get("ids", {})
        if e["kind"] == "thread-page" and e.get("status") == 200 and e.get("file") \
                and not (e.get("note") or "").startswith(thread.UNUSABLE) and "ti" in ids:
            out.setdefault((ids.get("scope"), ids["ti"]), []).append(e)
    return out


def refresh_tasks(cfg, threads, store, scopes=("public", "private")) -> tuple[list, dict]:
    """(tasks, counts): everything to fetch for the threads that are new or behind."""
    saved = saved_entries(store)
    tasks, counts = [], {"new": 0, "behind": 0, "current": 0}
    for t in threads:
        if t.scope not in scopes:
            continue
        state, fresh = thread_state(cfg, t, saved.get((t.scope, t.ti), []))
        counts[state] += 1
        if state == "new":
            tasks += plan.all_thread_tasks(cfg, [t], store, t.scope)
        tasks += fresh
    return tasks, counts


def list_keys(cfg, store) -> set:
    """Keys of every list page (saved or seeded), to be fetched again."""
    keys = {t.key for t in plan.seed_tasks(cfg) if t.kind in LIST_KINDS}
    keys |= {k for k, e in store.latest().items() if e["kind"] in LIST_KINDS}
    return keys


def support_keys(cfg) -> set:
    return {t.key for t in plan.support_seeds(cfg)}
