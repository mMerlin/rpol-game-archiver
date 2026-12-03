"""Tiddler JSON -> a single-file wiki, through the `tiddlywiki` CLI (Node). No request is ever made.

The work folder is a plain TiddlyWiki wiki folder: `tiddlywiki.info` (core themes), `tiddlers/` with the
RUBB plugin (taken from the base file `data/TiddlyWiki-rubb.html`, which ships inside the package) and the posts.
The plugin has to be loaded at boot, which is why it goes in `tiddlers/` and not into the output afterwards."""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]  # the repository folder, when run from a clone
BASE_WIKI = Path(__file__).resolve().parent / "data" / "TiddlyWiki-rubb.html"  # package data, installed with the code
# base-file tiddlers that the CLI supplies itself (same version) or that only hold session state
_SKIP = re.compile(r"^\$:/(core$|themes/tiddlywiki/|isEncrypted$|Import$|StoryList$|state/|status/)")
_STORE = re.compile(r'<script class="tiddlywiki-tiddler-store"[^>]*>([\s\S]*?)</script>')


class WikiError(Exception):
    pass


def read_store(path: Path) -> list:
    m = _STORE.search(Path(path).read_text(encoding="utf8"))
    if not m:
        raise WikiError(f"no tiddler store in {path}")
    return json.loads(m.group(1))


def find_cli() -> list:
    """The command that runs TiddlyWiki: $RPOL_TIDDLYWIKI, the project's node/node_modules, or the PATH."""
    env = os.environ.get("RPOL_TIDDLYWIKI")
    local = REPO / "node" / "node_modules" / "tiddlywiki" / "tiddlywiki.js"
    if env:
        return env.split()
    if local.exists():
        return [shutil.which("node") or "node", str(local)]
    if shutil.which("tiddlywiki"):
        return ["tiddlywiki"]
    raise WikiError("TiddlyWiki is not installed: run `npm install` in the node/ folder (needs Node.js)")


def base_tiddlers(base: Path = BASE_WIKI) -> list:
    return [t for t in read_store(base) if not _SKIP.match(t["title"])]


def core_versions(base: Path = BASE_WIKI) -> tuple:
    """(version of the core in the base file, version of the core the CLI carries)."""
    core = next(t for t in read_store(base) if t["title"] == "$:/core")
    theirs = REPO / "node" / "node_modules" / "tiddlywiki" / "package.json"
    return core.get("version"), (json.loads(theirs.read_text())["version"] if theirs.exists() else None)


def rpol_styles(base: Path = BASE_WIKI) -> dict:
    """A stylesheet tiddler for posts shown as the site's HTML (class `rpol`): the plugin's own rules for `.rubb-post`
    (colours, quotes, spoilers, ...) with the class swapped, so both kinds of post look the same. Generated from the
    plugin in the base file, so it follows the plugin."""
    plugin = next(t for t in read_store(base) if t["title"] == "$:/plugins/philduby/rubb")
    css = json.loads(plugin["text"])["tiddlers"]["$:/plugins/philduby/rubb/styles"]["text"]
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S).replace(".rubb-post", ".rpol")
    return {"title": "$:/rpol/styles", "type": "text/css", "tags": "$:/tags/Stylesheet",
            "text": css.strip() + "\n" + PAGE_CSS}


# The few layout classes of the site's own pages (cast, character information, ...) and the portraits.
PAGE_CSS = """
.rpol-portrait { float: left; max-width: 80px; margin: 0 8px 4px 0; }
.rpol-nav { font-size: 0.9em; padding: 2px 0 4px; margin-bottom: 6px; border-bottom: 1px solid #8884; }
.rpol-nav-here { font-weight: bold; }
.rpol-nav-off { opacity: 0.35; }
.rpol .portrait { float: left; margin: 0 8px 8px 0; }
.rpol .info_box { border: 1px solid #8884; padding: 6px; margin: 6px 0; }
.rpol .table { display: table; }
.rpol .tr { display: table-row; }
.rpol .td { display: table-cell; padding: 1px 6px; }
.rpol .dib { display: inline-block; vertical-align: top; }
.rpol .centre, .rpol .tac { text-align: center; }
.rpol .tar { text-align: right; }
.rpol .tal { text-align: left; }
.rpol .cb { clear: both; }
.rpol .sm, .rpol .med { font-size: 0.9em; }
""" + "".join(f".rpol .w-{n} {{ width: {n}%; }}\n" for n in range(5, 101, 5))



def write_folder(work: Path, tiddlers: list, site_title: str, default_open: list, base: Path = BASE_WIKI,
                subtitle: str = "") -> None:
    if work.exists():
        shutil.rmtree(work)
    (work / "tiddlers").mkdir(parents=True)
    (work / "tiddlywiki.info").write_text(json.dumps(
        {"description": "RPoL archive", "plugins": [], "themes": ["tiddlywiki/vanilla", "tiddlywiki/snowwhite"],
         "build": {}}, indent=1), encoding="utf8")
    (work / "tiddlers" / "base.json").write_text(json.dumps(base_tiddlers(base), ensure_ascii=False), encoding="utf8")
    site = [{"title": "$:/SiteTitle", "text": site_title}, {"title": "$:/SiteSubtitle", "text": subtitle},
            {"title": "$:/DefaultTiddlers", "text": " ".join(f"[[{t}]]" for t in default_open)}, rpol_styles(base)]
    (work / "tiddlers" / "site.json").write_text(json.dumps(site, ensure_ascii=False), encoding="utf8")
    (work / "tiddlers" / "posts.json").write_text(json.dumps(tiddlers, ensure_ascii=False), encoding="utf8")


def run_cli(work: Path, *args: str, timeout: int = 900) -> str:
    cmd = find_cli() + [str(work), *args]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0 or "Error" in p.stderr + p.stdout:
        raise WikiError(f"tiddlywiki failed ({p.returncode}): {(p.stderr or p.stdout).strip()[-600:]}")
    return p.stdout


def build(work: Path, out_file: Path) -> Path:
    out_file.parent.mkdir(parents=True, exist_ok=True)
    run_cli(work, "--output", str(out_file.parent), "--rendertiddler", "$:/core/save/all", out_file.name, "text/plain")
    return out_file


def render(work: Path, title: str, outdir: Path) -> str:
    """The HTML a tiddler renders to (used by the tests and for spot checks)."""
    outdir.mkdir(parents=True, exist_ok=True)
    run_cli(work, "--output", str(outdir), "--render", title, "r.html", "text/html")
    return (outdir / "r.html").read_text(encoding="utf8")


def render_batch(work: Path, titles: list, tmp: Path, timeout: int = 3600) -> dict:
    """{title: HTML} for many tiddlers (tagged `rpol-batch`) in one CLI run, each rendered by its own type."""
    from urllib.parse import quote
    out = tmp / "batch"
    if out.exists():
        shutil.rmtree(out)
    (work / "tiddlers" / "batch-template.json").write_text(json.dumps(
        [{"title": "$:/rpol/batch-template", "text": '<$transclude mode="block"/>'}]), encoding="utf8")
    run_cli(work, "--output", str(tmp), "--rendertiddlers", "[tag[rpol-batch]]", "$:/rpol/batch-template",
            "batch", "text/html", ".html", timeout=timeout)
    return {t: (out / (quote(t, safe="") + ".html")).read_text(encoding="utf8") for t in titles}
