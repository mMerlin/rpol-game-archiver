#!/usr/bin/env python3
"""Make the documentation's pictures from the demo, with a headless Chrome or Chromium.

    python3 docs/demo/make_demo.py --login       # first: the demo wiki and the transcripts
    python3 docs/demo/screenshots.py

Writes docs/images/archive.png (the demo archive in a browser) and docs/images/login.png (the demo site's login
page beside the real transcript of `rpol-scrape login`). It needs Chrome or Chromium (set RPOL_CHROME to its
command if it is not found); the pictures are committed, so the documentation does not need it.
"""
import html
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "src"))
import demo_site  # noqa: E402
from rpol_scrape import login  # noqa: E402

IMAGES = ROOT / "docs" / "images"
WIKI = ROOT / "docs" / "_site" / "demo.html"


def shoot(cmd, workdir: Path, url: str, out: Path, size=(1400, 900)):
    """One screenshot. A flatpak Chrome can write only under its own folder, so the file is made there and moved."""
    stage = Path.home() / ".var/app/com.google.Chrome" if cmd[:2] == ["flatpak", "run"] else workdir
    shot = stage / f"rpol-demo-shot-{os.getpid()}.png"
    profile = stage / f"rpol-demo-shot-profile-{os.getpid()}"
    args = cmd + ["--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
                  f"--window-size={size[0]},{size[1]}", "--virtual-time-budget=10000", f"--user-data-dir={profile}",
                  f"--screenshot={shot}", url]
    try:
        subprocess.run(args, capture_output=True, timeout=120, check=True)
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(shot, out)
    finally:
        shot.unlink(missing_ok=True)
        shutil.rmtree(profile, ignore_errors=True)


def terminal_page(transcript: str, login_png: str) -> str:
    return f"""<!doctype html><meta charset=utf-8><style>
body{{margin:0;background:#e8e6e1;font-family:system-ui,sans-serif;display:flex;flex-direction:column;gap:20px;padding:24px;height:100vh;box-sizing:border-box}}
.win{{display:flex;flex-direction:column;border-radius:10px;overflow:hidden;box-shadow:0 4px 18px #0005;min-width:0}}
.bar{{padding:8px 14px;font-size:14px;color:#fff;background:#444}}
.win.browser .bar{{background:#dee1e6;color:#333}}
.win.browser .url{{background:#fff;border-radius:14px;padding:3px 12px;font-size:13px}}
.body{{height:270px;background:#fff;overflow:hidden}} .body img{{width:100%;display:block}}
pre{{margin:0;padding:14px;background:#1e1e1e;color:#e6e6e6;font:15px/1.45 ui-monospace,monospace;white-space:pre-wrap;overflow:hidden}}
.cap{{font-size:13px;text-align:center;color:#555;margin-top:6px}}
</style>
<div class="win browser"><div class="bar"><span class="url">127.0.0.1:{demo_site_port} (the demo stand-in for rpol.net)</span></div>
<div class="body"><img src="{login_png}"></div></div>
<div class="win"><div class="bar">terminal</div><pre>{html.escape(transcript)}</pre></div>"""


demo_site_port = 8766


def main() -> int:
    cmd, _ = login.find_chrome()
    if not WIKI.exists() or not (HERE / "transcripts" / "01-login.txt").exists():
        print("run `python3 docs/demo/make_demo.py --login` first", file=sys.stderr)
        return 1
    work = Path(tempfile.mkdtemp(prefix="rpol-shots-"))
    # the demo wiki is served over loopback because the browser may not be allowed to read this folder
    site_dir = work / "site"
    site_dir.mkdir()
    shutil.copyfile(WIKI, site_dir / "index.html")
    wiki_srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(site_dir)))
    wiki_srv.RequestHandlerClass.log_message = lambda *a, **k: None
    threading.Thread(target=wiki_srv.serve_forever, daemon=True).start()
    demo = demo_site.make_server(demo_site_port)
    threading.Thread(target=demo.serve_forever, daemon=True).start()
    try:
        story = "[[7001/2]] [[7001/start]]"
        url = f"http://127.0.0.1:{wiki_srv.server_port}/index.html#" + quote("7001/2") + ":" + quote(story)
        shoot(cmd, work, url, IMAGES / "archive.png", (1400, 900))
        shoot(cmd, work, f"http://127.0.0.1:{demo_site_port}/", work / "loginpage.png", (700, 520))
        transcript = (HERE / "transcripts" / "01-login.txt").read_text(encoding="utf8")
        import base64
        b64 = base64.b64encode((work / "loginpage.png").read_bytes()).decode()
        page = work / "login.html"
        page.write_text(terminal_page(transcript, f"data:image/png;base64,{b64}"), encoding="utf8")
        pg_srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(work)))
        pg_srv.RequestHandlerClass.log_message = lambda *a, **k: None
        threading.Thread(target=pg_srv.serve_forever, daemon=True).start()
        shoot(cmd, work, f"http://127.0.0.1:{pg_srv.server_port}/login.html", IMAGES / "login.png", (800, 590))
        pg_srv.shutdown()
    finally:
        wiki_srv.shutdown()
        demo.shutdown()
        shutil.rmtree(work, ignore_errors=True)
    print("wrote", IMAGES / "archive.png", "and", IMAGES / "login.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
