"""The documentation wiki (docs/): every command has its page, the option reference is generated from the code,
links resolve, and every setting the code reads is described."""
import importlib.util
import re
import shutil
import tempfile
from pathlib import Path

import pytest

from test_wiki import needs_cli

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def docs():
    spec = importlib.util.spec_from_file_location("build_docs", ROOT / "docs" / "build_docs.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_docs_sources_have_no_problems(docs):
    assert docs.check() == []


def test_every_command_has_a_page_that_includes_its_generated_options(docs):
    pages = docs.source_tiddlers()
    for program, cmds in docs.commands().items():
        assert cmds, program
        assert f"{{{{{program} global options}}}}" in pages[program]["text"]
        for name in cmds:
            assert f"{{{{{program} {name} options}}}}" in pages[f"{program} {name}"]["text"]
            assert f"[[{program} {name}]]" in pages[program]["text"]


def test_the_generated_reference_lists_every_option_with_its_help(docs):
    gen = {t["title"]: t["text"] for t in docs.reference_tiddlers()}
    run = gen["rpol-scrape run options"]
    for opt in ("--max-requests", "--dry-run", "--all-threads", "--scope"):
        assert f"`{opt}`" in run
    assert "{public, private, both}" in run and "network requests this run" in run
    assert "`--version`" not in gen["rpol-build global options"]  # the version flag is not worth a row
    assert "`--exclude-thread`" in gen["rpol-build build options"]


def test_every_option_has_a_help_text(docs):
    import argparse
    for program in docs.PROGRAMS:
        def walk(p, where):
            for a in p._actions:
                if isinstance(a, argparse._SubParsersAction):
                    for n, sp in a.choices.items():
                        walk(sp, f"{where} {n}")
                elif not isinstance(a, argparse._HelpAction):
                    assert a.help, f"{where} {a.option_strings or a.dest} has no help text"
        walk(docs._parser(program), program)


def test_every_environment_variable_in_the_code_is_documented(docs):
    used = set()
    for f in (ROOT / "src").rglob("*.py"):
        used |= set(re.findall(r"\bRPOL_[A-Z_]*[A-Z]\b", f.read_text(encoding="utf8")))
    text = docs.source_tiddlers()["Settings and files"]["text"]
    assert used and {v for v in used if f"`{v}`" not in text} == set()


def test_the_responsible_use_page_keeps_the_site_terms_and_the_sharing_warning(docs):
    t = docs.source_tiddlers()["Responsible use"]["text"]
    assert "https://rpol.net/help/?t=faqs&page=tou" in t and "MIT" in t
    assert "falls under RPoL's rules" in t and "Ask the authors" in t


@needs_cli
def test_the_docs_wiki_builds_and_holds_the_generated_pages(docs, tmp_path):
    from rpol_build import wiki
    out = docs.build(tmp_path / "site")
    store = {t["title"]: t for t in wiki.read_store(out)}
    assert "rpol-build build options" in store and "Changelog" in store and "Start" in store
    assert store["$:/DefaultTiddlers"]["text"].strip() == "[[Start]] [[Quickstart]]"


def test_the_demo_images_are_png_files_and_every_page_reference_to_them_resolves(docs):
    pics = sorted((ROOT / "docs" / "images").glob("*.png"))
    assert {f.stem for f in pics} >= {"archive", "login"}
    assert all(f.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n" for f in pics)
    assert docs.check() == []  # the check includes the [img[...]] and {{Transcript ...}} references


@needs_cli
def test_the_demo_transcripts_match_what_the_programs_print_now(tmp_path):
    """Runs the real programs against the invented demo site (loopback only) and compares with the committed
    transcripts. The login transcript needs a browser and is not regenerated here."""
    import sys
    sys.path.insert(0, str(ROOT / "docs" / "demo"))
    import make_demo
    out = tmp_path / "tr"
    assert make_demo.main(["--out", str(tmp_path / "demo.html"), "--transcripts", str(out)]) == 0
    fresh = {f.name: f.read_text(encoding="utf8") for f in out.glob("*.txt")}
    kept = {f.name: f.read_text(encoding="utf8") for f in (ROOT / "docs" / "demo" / "transcripts").glob("*.txt")
            if f.name != "01-login.txt"}
    assert fresh == kept, "run `python3 docs/demo/make_demo.py` and commit the changed transcripts"
    assert "7001/start" in (tmp_path / "demo.html").read_text(encoding="utf8")
