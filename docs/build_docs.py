#!/usr/bin/env python3
"""Build the documentation wiki: one TiddlyWiki file, docs/_site/index.html.

Sources:
- docs/wiki/tiddlers/*.tid: the hand-written pages (TiddlyWiki wikitext).
- Generated here from the argparse definitions of `rpol-scrape` and `rpol-build`: for every program a page of the
  global options (`rpol-scrape global options`) and for every subcommand a page of its options
  (`rpol-scrape run options`). The hand-written page of a command includes its options page, so the option
  reference cannot drift from the code.
- Markdown files kept as files (CHANGELOG.md, THIRD-PARTY.md, CONTRIBUTING.md, SECURITY.md, docs/history/*.md, docs/dev/*.md), imported as Markdown tiddlers.

Usage: python3 docs/build_docs.py [--check] [--demo]    (--check only lists problems: pages missing, broken links, ...)
"""
import argparse
import base64
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "docs" / "wiki"
OUT = ROOT / "docs" / "_site"
sys.path.insert(0, str(ROOT / "src"))

DEMO = ROOT / "docs" / "demo"
IMAGES = ROOT / "docs" / "images"
PROGRAMS = {"rpol-scrape": "rpol_scrape.cli", "rpol-build": "rpol_build.cli"}
# Markdown files that are imported as they are: title -> (path, tags)
MARKDOWN = {
    "Changelog": (ROOT / "CHANGELOG.md", "Reference"),
    "Third-party software": (ROOT / "THIRD-PARTY.md", "Contents"),
    "Contributing": (ROOT / "CONTRIBUTING.md", "Developer"),
    "Security policy": (ROOT / "SECURITY.md", "Reference"),
    "RPoL site structure": (ROOT / "docs" / "dev" / "rpol-site-structure.md", "Developer"),
    "History: scraper design": (ROOT / "docs" / "history" / "scraper-design.md", "History"),
    "History: scraper plan": (ROOT / "docs" / "history" / "scraper-implementation-plan.md", "History"),
    "History: build plan": (ROOT / "docs" / "history" / "build-implementation-plan.md", "History"),
}


def _parser(program: str):
    import importlib
    return importlib.import_module(PROGRAMS[program])._parser()


def _subcommands(parser) -> dict:
    for a in parser._actions:
        if isinstance(a, argparse._SubParsersAction):
            return dict(a.choices)
    return {}


def _cell(text) -> str:
    """Text for a wikitext table cell: no markup, no pipes, no tags (the help texts use `backticks` for code)."""
    text = str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("|", "&#124;")
    return re.sub(r"\s+", " ", text).strip()


def _option_rows(parser) -> list:
    rows = []
    for a in parser._actions:
        if isinstance(a, (argparse._HelpAction, argparse._SubParsersAction, argparse._VersionAction)):
            continue
        if a.option_strings:
            name = ", ".join(a.option_strings)
        else:
            name = a.metavar or a.dest
        takes = "" if a.nargs == 0 else (a.metavar or a.dest.upper())
        if a.choices:
            takes = "{" + ", ".join(map(str, a.choices)) + "}"
        default = "" if a.default in (None, False, argparse.SUPPRESS) else str(a.default)
        rows.append((name, takes, default, "yes" if a.required else "", a.help or ""))
    return rows


def _options_table(parser) -> str:
    rows = _option_rows(parser)
    if not rows:
        return "This command takes no options.\n"
    out = ["|!Option |!Value |!Default |!Required |!Meaning |"]
    for name, takes, default, required, helptext in rows:
        out.append(f"|`{name}` |{_cell(takes)} |{_cell(default)} |{required} |{_cell(helptext)} |")
    return "\n".join(out) + "\n"


def reference_tiddlers() -> list:
    """The generated pages: `<program> global options` and `<program> <command> options`."""
    out = []
    for program in PROGRAMS:
        top = _parser(program)
        out.append({"title": f"{program} global options", "tags": "Generated",
                    "text": f"''Usage:'' `{program} [global options] <command> [command options]`\n\n" + _options_table(top)})
        for name, sub in _subcommands(top).items():
            usage = re.sub(r"\s+", " ", sub.format_usage().replace("usage: ", "")).strip()
            out.append({"title": f"{program} {name} options", "tags": "Generated",
                        "text": f"''Usage:'' `{usage}`\n\n" + _options_table(sub)})
    return out


def demo_tiddlers() -> list:
    """`Transcript <name>` (the demo's recorded output, as a code block) and `Image <name>` (docs/images/*.png)."""
    out = []
    for f in sorted((DEMO / "transcripts").glob("*.txt")):
        name = re.sub(r"^\d+-", "", f.stem)
        out.append({"title": f"Transcript {name}", "tags": "Generated", "text": "```\n" + f.read_text(encoding="utf8") + "```\n"})
    for f in sorted(IMAGES.glob("*.png")):
        out.append({"title": f"Image {f.stem}", "type": "image/png", "tags": "Generated",
                    "text": base64.b64encode(f.read_bytes()).decode("ascii")})
    return out


def commands() -> dict:
    """{program: [subcommand names]} as the code defines them."""
    return {p: list(_subcommands(_parser(p))) for p in PROGRAMS}


# ---- reading the hand-written pages ----

def read_tid(path: Path) -> dict:
    head, _, body = path.read_text(encoding="utf8").partition("\n\n")
    fields = dict(line.split(": ", 1) for line in head.splitlines() if ": " in line)
    fields["text"] = body
    return fields


def source_tiddlers() -> dict:
    return {t["title"]: t for t in (read_tid(p) for p in sorted((SRC / "tiddlers").glob("*.tid")))}


_LINKS = [re.compile(r"\[\[(?:[^\]|]*\|)?([^\]]+)\]\]"), re.compile(r"\{\{([^{}|!]+)(?:\|\|[^{}]*)?\}\}"),
          re.compile(r"<\$link to=\"([^\"]+)\""), re.compile(r"\[img(?:\[[^\]|]*\|)?\[([^\]]+)\]\]")]


_FENCE = re.compile(r"^```.*?^```", re.S | re.M)
_INLINE_CODE = re.compile(r"`[^`\n]*`")
_OK_TAGS = {"a", "br", "span", "div", "code", "pre", "kbd", "em", "strong", "sup", "sub"}


def _stray_tags(text: str) -> list:
    text = _INLINE_CODE.sub("", _FENCE.sub("", text))
    return [m for m in re.findall(r"<([A-Za-z][\w-]*)", text) if m not in _OK_TAGS]


def check() -> list:
    """Problems with the sources: a list of strings, empty when all is well."""
    problems = []
    pages = source_tiddlers()
    generated = {t["title"] for t in reference_tiddlers() + demo_tiddlers()}
    known = set(pages) | generated | set(MARKDOWN) | {"$:/DefaultTiddlers"}
    for program, cmds in commands().items():
        for title in (f"{program} global options",):
            if f"{{{{{title}}}}}" not in pages.get(program, {}).get("text", ""):
                problems.append(f"page '{program}' does not include '{title}'")
        for name in cmds:
            page = pages.get(f"{program} {name}")
            if page is None:
                problems.append(f"no page '{program} {name}' for the command `{program} {name}`")
            elif f"{{{{{program} {name} options}}}}" not in page["text"]:
                problems.append(f"page '{program} {name}' does not include '{program} {name} options'")
            if f"[[{program} {name}]]" not in pages.get(program, {}).get("text", ""):
                problems.append(f"page '{program}' does not list the command '{name}'")
    for title, t in pages.items():
        for rx in _LINKS:
            for target in rx.findall(t["text"]):
                target = target.strip()
                if target.startswith(("http:", "https:", "mailto:", "#")) or "<<" in target or "$:/" in target:
                    continue
                if target not in known:
                    problems.append(f"page '{title}' links to '{target}', which does not exist")
    for title, t in pages.items():  # a literal <name> outside code would be read as an HTML tag
        for tag in _stray_tags(t["text"]):
            problems.append(f"page '{title}' has '<{tag}' outside code; put it in backticks")
    for title, (path, _tags) in MARKDOWN.items():
        if not path.exists():
            problems.append(f"missing file for '{title}': {path.relative_to(ROOT)}")
    return problems


def build(out_dir: Path = OUT) -> Path:
    from rpol_build import wiki
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "wiki"
        shutil.copytree(SRC, work)
        extra = reference_tiddlers() + demo_tiddlers()
        for title, (path, tags) in MARKDOWN.items():
            extra.append({"title": title, "type": "text/markdown", "tags": tags, "text": path.read_text(encoding="utf8")})
        (work / "tiddlers" / "generated.json").write_text(json.dumps(extra, ensure_ascii=False), encoding="utf8")
        out_dir.mkdir(parents=True, exist_ok=True)
        wiki.run_cli(work, "--output", str(out_dir), "--rendertiddler", "$:/core/save/all", "index.html", "text/plain")
    return out_dir / "index.html"


def main(argv=None) -> int:
    a = argparse.ArgumentParser(description="Build the documentation wiki (docs/_site/index.html).")
    a.add_argument("--check", action="store_true", help="only list problems in the sources")
    a.add_argument("--demo", action="store_true", help="also build the demo archive, docs/_site/demo.html (see docs/demo/)")
    args = a.parse_args(argv)
    problems = check()
    for p in problems:
        print("problem:", p)
    if args.check or problems:
        return 1 if problems else 0
    print("wrote", build())
    if args.demo:  # runs the real programs against the invented demo site; the committed transcripts are not touched
        sys.path.insert(0, str(DEMO))
        import make_demo
        with tempfile.TemporaryDirectory() as tmp:
            return make_demo.main(["--out", str(OUT / "demo.html"), "--transcripts", str(Path(tmp) / "transcripts")])
    return 0


if __name__ == "__main__":
    sys.exit(main())
