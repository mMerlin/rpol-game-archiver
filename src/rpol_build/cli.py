import argparse
import json
import sys

from rpol_scrape import __version__, cli as scrape_cli, config, layout, runner, store

from . import check, images as images_mod, records, survey as survey_mod, tiddlers, wiki


def _parser():
    p = argparse.ArgumentParser(prog="rpol-build", description="Stage 2: build records and the wiki from saved files "
                                                               "(never touches the network).")
    p.add_argument("--version", action="version", version=f"rpol-build {__version__}")
    p.add_argument("--game", help="game id or (part of) its name; or RPOL_GAME")
    p.add_argument("--data-dir", help="data folder (default ./data, or RPOL_DATA)")
    sub = p.add_subparsers(dest="cmd", required=True)
    pa = sub.add_parser("parse", help="write the records to data/build/<game>/")
    pa.add_argument("--scope", choices=["public", "private"], help="only public or only private threads")
    pa.add_argument("--thread", metavar="TI[,TI]", help="only these threads (their files are rewritten, the rest is kept)")
    sub.add_parser("survey", help="count the HTML constructs in the posts that have no RUBB source")
    cp = sub.add_parser("convert", help="convert those posts to RUBB where the plugin renders the same HTML (render check)")
    cp.add_argument("--scope", choices=["public", "private"], help="only public or only private threads")
    cp.add_argument("--thread", metavar="TI[,TI]", help="only these threads")
    kp = sub.add_parser("catalogue", help="render every RUBB source with the plugin and compare it with the site's page")
    kp.add_argument("--scope", choices=["public", "private"], help="only public or only private threads")
    kp.add_argument("--thread", metavar="TI[,TI]", help="only these threads")
    bp = sub.add_parser("build", help="build a wiki file from the records of the chosen threads (run `parse` first)")
    bp.add_argument("--thread", metavar="TI[,TI]", help="thread id(s) to include (default: all of them)")
    bp.add_argument("--scope", choices=["public", "private"], help="only the public or only the private thread")
    bp.add_argument("--exclude-scope", choices=["public", "private"], help="leave out every thread of that scope "
                    "(and, for private, the own-account pages)")
    bp.add_argument("--exclude-thread", metavar="[SCOPE/]TI[,...]", help="leave out these threads (a bare id "
                    "matches both scopes)")
    bp.add_argument("--name", help="output file name without .html (default <gi>-<slug>, with -thread-<ti>... when partial)")
    bp.add_argument("--no-converted", action="store_true", help="show posts without a source as the site's HTML only")
    bp.add_argument("--no-images", action="store_true", help="embed no images (all keep their original address)")
    bp.add_argument("--image-max-kb", type=int, default=images_mod.DEFAULT_MAX_BYTES // 1024,
                    help="largest image to embed, in KB (default %(default)s)")
    bp.add_argument("--image-budget-mb", type=int, default=images_mod.DEFAULT_BUDGET // (1024 * 1024),
                    help="total size of embedded images, in MB (default %(default)s)")
    bp.add_argument("--image-max-count", type=int, default=images_mod.DEFAULT_MAX_COUNT,
                    help="most images to embed (default %(default)s)")
    rp = sub.add_parser("report", help="print the report of the last parse")
    rp.add_argument("--json", action="store_true", help="machine-readable output")
    sub.add_parser("check", help="compare the records with the scraper's own counts (`rpol-scrape report`)")
    return p


def cmd_parse(cfg, st, a, log=print) -> int:
    rep = records.parse(cfg, st, log, only_scope=a.scope,
                        only_threads=[x.strip() for x in a.thread.split(",")] if a.thread else None)
    log(f"records written to {records.build_dir(cfg)}"
        + (" (partial run: only the post files; threads, characters, pages and images were not rewritten)"
           if rep.get("partial") else ""))

    for line in lines(rep):
        log(line)
    return 0


def cmd_survey(cfg, log=print) -> int:
    bdir = records.build_dir(cfg)
    if not (bdir / "posts").exists():
        log("no records yet: run `rpol-build parse` first")
        return 1
    data = survey_mod.survey(bdir)
    for line in survey_mod.lines(data):
        log(line)
    log(f"full lists in {survey_mod.write(bdir, data)}")
    return 0


def _only(a):
    return [x.strip() for x in a.thread.split(",")] if a.thread else None


def cmd_convert(cfg, a, log=print) -> int:
    bdir = records.build_dir(cfg)
    if not (bdir / "posts").exists():
        log("no records yet: run `rpol-build parse` first")
        return 1
    try:
        res = check.convert_all(bdir, _only(a), a.scope, log=log)
    except wiki.WikiError as e:
        log(str(e))
        return 1
    log(f"{res['converted']} of {res['posts']} converted and checked (the plugin renders the RUBB to the same HTML as the "
        f"site), {res['fallback']} stay as the site's HTML; {res['lossy']} flagged lossy")
    for why, n in res["reasons"][:12]:
        log(f"  {n:5d}  {why}")
    log(f"written to {bdir / check.CONVERSIONS}" if res["written"] else "partial run: conversions.jsonl not rewritten")
    return 0


def cmd_catalogue(cfg, st, a, log=print) -> int:
    bdir = records.build_dir(cfg)
    if not (bdir / "posts").exists():
        log("no records yet: run `rpol-build parse` first")
        return 1
    try:
        res = check.catalogue_all(cfg, st, bdir, _only(a), a.scope, log=log)
    except wiki.WikiError as e:
        log(str(e))
        return 1
    p = res["posts"]
    log(f"the plugin's rendering of the source matches the site's page for {p['match']} posts and differs for {p['differ']}")
    for k, v in res["notes"].items():
        log(f"  {v:5d} differing posts: {k}")
    log("per construct in the source (posts / match / differ):")
    for k, v in list(res["constructs"].items())[:25]:
        log(f"  {k:32s} {v['posts']:5d} {v['match']:5d} {v['differ']:5d}")
    log(f"full catalogue with samples in {bdir / 'pair-catalogue.json'}" if not (a.scope or a.thread)
        else "partial run: pair-catalogue.json not rewritten")
    return 0


def game_name(cfg) -> str:
    """The game's name from the saved games list (no request), else the folder name."""
    try:
        for g in scrape_cli.load_games(cfg, allow_fetch=False, log=lambda *_: None) or []:
            if str(g.gi) == str(cfg.game):
                return g.name
    except Exception:
        pass
    return records.build_dir(cfg).name


def _ids(text) -> list:
    return [x.strip() for x in (text or "").split(",") if x.strip()]


def select_threads(threads: list, a) -> tuple[list, list]:
    """[(scope, ti)] chosen by --thread, --scope, --exclude-scope and --exclude-thread, and the problems found.
    An excluded thread is `<ti>` (both scopes) or `public/<ti>` / `private/<ti>`."""
    problems = []
    keys = [(t["scope"], t["ti"]) for t in threads]
    want = _ids(a.thread)
    if want:
        select = [k for k in keys if k[1] in want]
        select.sort(key=lambda k: (want.index(k[1]), k[0]))
        problems += [f"no such thread in the records: {w}" for w in want if w not in {ti for _, ti in select}]
    else:
        select = sorted(keys, key=lambda k: (k[0], int(k[1])))
    if a.scope:
        select = [k for k in select if k[0] == a.scope]
    if getattr(a, "exclude_scope", None):
        select = [k for k in select if k[0] != a.exclude_scope]
    for x in _ids(getattr(a, "exclude_thread", None)):
        scope, _, ti = x.rpartition("/")
        if scope not in ("", "public", "private") or not any(k[1] == ti and scope in ("", k[0]) for k in keys):
            problems.append(f"no such thread to exclude: {x}")
        select = [k for k in select if not (k[1] == ti and scope in ("", k[0]))]
    if not select and not problems:
        problems.append("no threads left to build")
    return select, problems


def output_name(slug: str, a, select: list) -> str:
    """<gi>-<slug> for the whole game; otherwise suffixes that say what was chosen or left out."""
    if a.name:
        return a.name
    name = slug + (f"-{a.scope}" if a.scope else "")
    if a.thread:
        name += "-thread-" + "-".join(dict.fromkeys(ti for _, ti in select))
    if getattr(a, "exclude_scope", None):
        name += f"-no-{a.exclude_scope}"
    ex = _ids(getattr(a, "exclude_thread", None))
    if ex:
        name += "-without-" + "-".join(x.replace("/", "-") for x in ex)
    return name


def is_partial(a) -> bool:
    return bool(a.thread or a.scope or getattr(a, "exclude_scope", None) or getattr(a, "exclude_thread", None))


def cmd_build(cfg, a, log=print) -> int:
    bdir = records.build_dir(cfg)
    threads = records.read_jsonl(bdir / "threads.jsonl")
    if not threads:
        log("no records yet: run `rpol-build parse` first")
        return 1
    select, problems = select_threads(threads, a)
    if problems:
        for p in problems:
            log(p)
        return 1
    partial = is_partial(a)
    gi, slug = cfg.game, bdir.name
    name = output_name(slug, a, select)
    # own-account pages are private: left out only when private content is left out on purpose
    private_ok = a.scope != "public" and getattr(a, "exclude_scope", None) != "private"
    try:
        raw_dir = store.find_game_dir(cfg.raw_root, cfg.game)
        box = images_mod.ImageBox(gi, bdir, raw_dir, max_bytes=a.image_max_kb * 1024,
                                  budget=a.image_budget_mb * 1024 * 1024, max_count=a.image_max_count,
                                  enabled=not a.no_images)
        items, counts = tiddlers.build_tiddlers(
            bdir, gi, select, use_conversions=not a.no_converted, raw_dir=raw_dir, base_url=cfg.base_url,
            images=box, pages=True, private_pages=private_ok)
        items += box.tiddlers() + tiddlers.filter_tiddlers() + [tiddlers.views_tiddler(gi), tiddlers.nav_template()]
        title = game_name(cfg)
        items.append(tiddlers.start_tiddler(gi, title, select, threads, partial, counts["page_list"]))
        out = cfg.data_dir / "out" / slug
        mine, theirs = wiki.core_versions()
        if theirs and mine != theirs:
            log(f"warning: the base wiki has TiddlyWiki {mine} but the installed CLI is {theirs}")
        work = out / f"work-{name}"
        n_priv = counts["private_threads"]
        sub = (f"{len(select) - n_priv} public + {n_priv} private threads, {counts['posts']} posts"
               + ("" if not partial else " (partial)"))
        wiki.write_folder(work, items, title, [f"{gi}/start"], subtitle=sub)
        path = wiki.build(work, out / f"{name}.html")
    except wiki.WikiError as e:
        log(str(e))
        return 1
    rep = build_report(cfg, a, path, select, partial, counts, box, len(items))
    rpath = out / f"{name}.report.json"
    rpath.write_text(json.dumps(rep, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf8")
    for line in build_lines(rep):
        log(line)
    log(f"build report in {rpath}")
    log(f"tiddler JSON kept in {work / 'tiddlers'}")
    return 0


def build_report(cfg, a, path, select, partial, counts, box, n_tiddlers) -> dict:
    """Everything a reader needs before sharing the file: what it holds, what is private, what was left out."""
    import hashlib
    bdir = records.build_dir(cfg)
    parsed = {}
    if (bdir / "build-report.json").exists():
        parsed = json.loads((bdir / "build-report.json").read_text(encoding="utf8"))
    flags = {}
    for sc, c in (parsed.get("scopes") or {}).items():
        if any(s == sc for s, _ in select):
            for k, v in c.items():
                if k.startswith("flag:") or k == "rolls":
                    flags[k.replace("flag:", "")] = flags.get(k.replace("flag:", ""), 0) + v
    plugin = next((t for t in wiki.base_tiddlers() if t["title"] == "$:/plugins/philduby/rubb"), {})
    mine, theirs = wiki.core_versions()
    by_status = {}
    for c in records.read_jsonl(bdir / "characters.jsonl"):
        by_status[c.get("status", "")] = by_status.get(c.get("status", ""), 0) + 1
    return {
        "file": path.name, "bytes": path.stat().st_size,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "tiddlers": n_tiddlers,
        "selection": {"partial": partial, "thread": a.thread or "", "scope": a.scope or "",
                      "exclude_scope": getattr(a, "exclude_scope", None) or "",
                      "exclude_thread": getattr(a, "exclude_thread", None) or "",
                      "threads": [f"{sc}/{ti}" for sc, ti in select]},
        "threads": {"total": counts["threads"], "private": counts["private_threads"]},
        "posts": {"total": counts["posts"], "private": counts["private_posts"], "by_source": counts["by_source"]},
        "private_content": {"threads": counts["private_threads"], "posts": counts["private_posts"],
                            "pages": counts["private_pages"]},
        "characters": {"total": counts["characters"], "by_status": by_status, "descriptions": counts["descriptions"]},
        "pages": {"included": [t for t, _c, _m in counts["page_list"]], "left_out": counts["pages_skipped"]},
        "private_recipients": counts.get("recipients", 0),
        "records": {"rolls": flags.pop("rolls", 0), "flags": flags},
        "images": box.report(),
        "versions": {"tiddlywiki_base": mine, "tiddlywiki_cli": theirs, "rubb_plugin": plugin.get("version", "")},
    }


def build_lines(rep: dict) -> list:
    p, src = rep["posts"], rep["posts"]["by_source"]
    ir = rep["images"]
    out = [f"wrote {rep['file']} ({rep['bytes'] // 1024} KB, {rep['tiddlers']} tiddlers): {rep['threads']['total']} "
           f"thread(s), {p['total']} posts ({src.get('edit', 0) + src.get('quote', 0)} from the author's RUBB source, "
           f"{src.get('converted', 0)} converted from the site's HTML, {src.get('html-fallback', 0) + src.get('html', 0)} "
           f"left as the site's HTML), {rep['characters']['total']} character(s) "
           f"({rep['characters']['descriptions']} with a description), {len(rep['pages']['included'])} supporting page(s)"]
    pc = rep["private_content"]
    out.append("private content: " + (f"{pc['threads']} thread(s), {pc['posts']} post(s), {pc['pages']} own-account "
                                      f"page(s); check before sharing" if any(pc.values()) else "none"))
    out.append(f"images: {ir['embedded']} embedded ({ir['embedded_bytes'] // 1024} KB), {len(ir['left_out'])} left out"
               + "".join(f"\n  left out: {x['url']}: {x['reason']}" for x in ir["left_out"]))
    if rep["pages"]["left_out"]:
        out.append(f"pages not included: {', '.join(rep['pages']['left_out'])}")
    fl = rep["records"]["flags"]
    if fl or rep["records"]["rolls"]:
        out.append(f"records: {rep['records']['rolls']} roll(s)" + "".join(f", {v} {k}" for k, v in sorted(fl.items())))
    return out


def lines(rep: dict) -> list:
    out = []
    for sc, c in sorted(rep["scopes"].items()):
        srcs = ", ".join(f"{c.get(k, 0)} {k[7:]}" for k in sorted(c) if k.startswith("source:"))
        flags = ", ".join(f"{c[k]} {k[5:]}" for k in sorted(c) if k.startswith("flag:"))
        out.append(f"{sc}: {c.get('threads', 0)} threads, {c.get('posts', 0)} posts ({srcs}); "
                   f"{c.get('identical_repeats_dropped', 0)} identical repeat(s) dropped; {c.get('rolls', 0)} roll(s)"
                   + (f"; flags: {flags}" if flags else ""))
    if rep.get("partial"):
        return out
    ch = rep["characters"]
    out.append(f"characters: {ch['records']} ({ch['deleted']} deleted); {ch['no_character_id_posts']} post(s) by "
               f"{ch['no_character_id_names']} name(s) with no character id")
    out.append(f"supporting pages: {rep['pages']}; images: {rep['images']['records']} ({rep['images']['failed']} failed)")
    if rep["unsaved_threads"]:
        out.append(f"threads in the lists with no saved pages: {', '.join(rep['unsaved_threads'])}")
    if rep["unlisted_saved_threads"]:
        out.append(f"saved threads missing from the lists: {', '.join(rep['unlisted_saved_threads'])}")
    return out


def cmd_report(cfg, a, log=print) -> int:
    path = records.build_dir(cfg) / "build-report.json"
    if not path.exists():
        log("no build report yet: run `rpol-build parse`")
        return 1
    rep = json.loads(path.read_text(encoding="utf8"))
    for line in ([json.dumps(rep, ensure_ascii=False, indent=1)] if a.json else lines(rep)):
        log(line)
    return 0


def cmd_check(cfg, st, log=print) -> int:
    """The records must agree with what the scraper's report counts from the same raw files."""
    from rpol_scrape import report as scrape_report
    path = records.build_dir(cfg) / "build-report.json"
    if not path.exists():
        log("no build report yet: run `rpol-build parse`")
        return 1
    rep = json.loads(path.read_text(encoding="utf8"))
    theirs = scrape_report.build(cfg, runner.open_stores(cfg))
    bad = 0
    for sc in ("public", "private"):
        mine, t = rep["scopes"].get(sc, {}), theirs["scopes"][sc]
        for label, a_, b_ in (("threads", mine.get("threads", 0), t["saved"]), ("posts", mine.get("posts", 0), t["messages"])):
            ok = a_ == b_
            bad += not ok
            log(f"{'ok' if ok else 'DIFFERENT'}: {sc} {label}: records {a_}, scraper report {b_}")
    have = sum(c.get("source:edit", 0) + c.get("source:quote", 0) + c.get("flag:source-ambiguous", 0)
               for c in rep["scopes"].values())
    want = theirs["sources"]["counts"].get("collected", 0)
    ok = have == want
    bad += not ok
    log(f"{'ok' if ok else 'DIFFERENT'}: posts with a collected source: records {have} (including those set aside as "
        f"ambiguous), scraper report {want}")
    return 1 if bad else 0


def main(argv=None) -> int:
    a = _parser().parse_args(argv)
    try:
        cfg = config.from_env(None, data_dir=a.data_dir)
    except config.ConfigError as e:
        print(e, file=sys.stderr)
        return runner.EXIT_CONFIG
    if not scrape_cli.choose_game(cfg, a.game, allow_fetch=False):  # never fetches
        return runner.EXIT_CONFIG
    st = runner.open_stores(cfg)[layout.GAME]
    if st is None:
        print("no raw game folder yet: run the scraper first", file=sys.stderr)
        return runner.EXIT_CONFIG
    if a.cmd == "parse":
        return cmd_parse(cfg, st, a)
    if a.cmd == "build":
        return cmd_build(cfg, a)
    if a.cmd == "survey":
        return cmd_survey(cfg)
    if a.cmd == "convert":
        return cmd_convert(cfg, a)
    if a.cmd == "catalogue":
        return cmd_catalogue(cfg, st, a)
    if a.cmd == "check":
        return cmd_check(cfg, st)
    return cmd_report(cfg, a)


if __name__ == "__main__":
    sys.exit(main())
