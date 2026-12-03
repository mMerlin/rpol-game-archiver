"""Completion report: what the archive covers and what it lacks. Reads saved files only; no requests."""
from collections import Counter

from . import characters, inventory, layout, plan, sources, thread, update


def build(cfg, stores) -> dict:
    gst = stores[layout.GAME]
    threads, _ = inventory.build(stores)
    saved = update.saved_entries(gst)
    out = {"game": cfg.game, "scopes": {}, "sources": {}, "characters": {}, "supporting": {}, "requests": {},
           "gaps": []}
    reasons, src = Counter(), Counter()
    for scope in ("public", "private"):
        mine = [t for t in threads if t.scope == scope]
        sc = {"listed": len(mine), "saved": 0, "behind": 0, "new": 0, "messages": 0, "check_items": 0}
        for t in mine:
            state, _tasks = update.thread_state(cfg, t, saved.get((scope, t.ti), []))
            if state == "new":
                sc["new"] += 1
                out["gaps"].append(f"{scope} thread {t.ti} ({t.title}) has no saved pages")
                continue
            sc["saved"] += 1
            if state == "behind":
                sc["behind"] += 1
                out["gaps"].append(f"{scope} thread {t.ti} ({t.title}) is behind the list: run `update`")
            pages = thread.saved_pages(gst, scope, t.ti)
            checks = [x for x in thread.check_thread(pages, None if t.replies is None else t.replies + 1)
                      if x.startswith("CHECK")]
            sc["check_items"] += len(checks)
            out["gaps"] += [f"{scope} thread {t.ti}: {x}" for x in checks]
            items = sources.plan_thread(pages, t.closed, cfg.base_url)
            sc["messages"] += len(items)
            lines = sources.read_lines(sources.path_for(gst.base, scope, t.ti, t.title))
            for it in items:
                line = lines.get(it.msg)
                if line is None:
                    src["not yet requested" if it.via != "none" else "not yet noted"] += 1
                elif line.get("status") == sources.OK:
                    src["collected"] += 1
                elif line.get("status") == sources.NO_SOURCE:
                    src["form had no text"] += 1
                    reasons[line.get("reason", "")[:80]] += 1
                else:
                    src["none"] += 1
                    reasons[line.get("reason", "")] += 1
        out["scopes"][scope] = sc
    out["sources"] = {"counts": dict(src), "no_source_reasons": dict(reasons)}
    chars, anonymous = characters.build(gst, cfg)
    out["characters"] = {"seen": len(chars), "deleted": sum(c.status == "deleted" for c in chars),
                         "posts_without_character_id": sum(anonymous.values())}
    latest = gst.latest()
    kinds = Counter()
    failed = Counter()
    for e in latest.values():
        if plan.is_done(e):
            kinds[e["kind"]] += 1
        elif plan.is_failed(e):
            failed[e["kind"]] += 1
            out["gaps"].append(f"failed {e['kind']} {e['url']} ({e.get('status')})")
    out["supporting"] = {"done": dict(kinds), "failed": dict(failed)}
    for k in ("cast", "game-info", "map", "my-character", "rolls", "dice-roller", "scratchpad"):
        if not kinds.get(k):
            out["gaps"].append(f"no saved {k} page (run with --supporting)")
    ents = [e for e in gst.entries()]
    times = [e["elapsed"] for e in ents if e.get("elapsed")]
    stats = Counter(e.get("status") for e in ents)
    out["requests"] = {
        "manifest_entries": len(ents), "by_status": {str(k): v for k, v in sorted(stats.items(), key=str)},
        "mean_seconds_per_page": round(sum(times) / len(times), 2) if times else None,
        "delay_setting": cfg.delay}
    missing = gst.missing_files()
    if missing:
        out["gaps"].append(f"{len(missing)} saved file(s) are missing from disk")
    return out


def lines(d: dict) -> list:
    out = [f"report for game {d['game']}"]
    for sc, v in d["scopes"].items():
        out.append(f"{sc}: {v['saved']} of {v['listed']} threads saved ({v['behind']} behind the list, "
                   f"{v['new']} not saved); {v['messages']} posts; {v['check_items']} consistency item(s)")
    s = d["sources"]["counts"]
    out.append("post sources: " + (", ".join(f"{n} {k}" for k, n in sorted(s.items())) or "none yet"))
    for why, n in sorted(d["sources"]["no_source_reasons"].items(), key=lambda kv: -kv[1]):
        out.append(f"  {n:6d} without source: {why or '(no reason)'}  -> build from the rendered HTML")
    c = d["characters"]
    out.append(f"characters: {c['seen']} seen in threads, {c['deleted']} deleted; "
               f"{c['posts_without_character_id']} post(s) with no character id")
    sp = d["supporting"]
    out.append("pages saved: " + ", ".join(f"{k} {n}" for k, n in sorted(sp["done"].items())))
    if sp["failed"]:
        out.append("failed: " + ", ".join(f"{k} {n}" for k, n in sorted(sp["failed"].items())))
    r = d["requests"]
    out.append(f"manifest: {r['manifest_entries']} entries, statuses {r['by_status']}; mean "
               f"{r['mean_seconds_per_page']} s per page at a delay setting of {r['delay_setting']} s")
    out.append(f"gaps: {len(d['gaps'])}" + (":" if d["gaps"] else ""))
    out += ["  " + g for g in d["gaps"][:40]]
    if len(d["gaps"]) > 40:
        out.append(f"  ... {len(d['gaps']) - 40} more (use --json)")
    return out
