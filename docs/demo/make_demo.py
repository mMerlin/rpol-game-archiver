#!/usr/bin/env python3
"""Run the real programs against the invented demo site and keep what they print.

    python3 docs/demo/make_demo.py [--login] [--out docs/_site/demo.html] [--keep-transcripts-unchanged]

What it does, all inside one new temporary folder (never your own data, cookie file or browser profile):
1. starts docs/demo/demo_site.py on the loopback address;
2. with --login, runs `rpol-scrape login` against it in a headless browser that has a new, empty profile;
   without it, writes a demo cookie file by hand;
3. runs the commands of the walkthrough (`rpol-scrape ...`, then `rpol-build ...`) and records the output as
   docs/demo/transcripts/NN-name.txt (volatile values such as the temporary folder and times are replaced);
4. copies the wiki it built to --out (default docs/_site/demo.html).

The transcripts are committed, so the documentation builds without running this. The test suite runs it again
(without --login) and fails if the committed transcripts are out of date.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
import demo_site  # noqa: E402

GAME_NAME = demo_site.GAME
TRANSCRIPTS = HERE / "transcripts"
PORT = 8765
BASE = f"http://127.0.0.1:{PORT}"
BIN = Path(sys.executable).parent  # the programs installed beside this Python

# (transcript name, program, command words as the reader types them, extra words used when running only)
WALKTHROUGH = [
    ("02-games", "rpol-scrape", ["games"]),
    ("03-first-run", "rpol-scrape", ["--game", GAME_NAME, "run"]),
    ("04-inventory", "rpol-scrape", ["--game", GAME_NAME, "inventory"]),
    ("05-threads", "rpol-scrape", ["--game", GAME_NAME, "run", "--all-threads", "--scope", "both", "--max-requests", "20"]),
    ("06-supporting", "rpol-scrape", ["--game", GAME_NAME, "run", "--supporting", "--images", "--max-requests", "40"]),
    ("07-sources", "rpol-scrape", ["--game", GAME_NAME, "sources", "--scope", "both", "--max-requests", "40"]),
    ("08-status", "rpol-scrape", ["--game", GAME_NAME, "status"]),
    ("09-report", "rpol-scrape", ["--game", GAME_NAME, "report"]),
    ("10-characters", "rpol-scrape", ["--game", GAME_NAME, "characters"]),
    ("11-parse", "rpol-build", ["--game", GAME_NAME, "parse"]),
    ("12-check", "rpol-build", ["--game", GAME_NAME, "check"]),
    ("13-convert", "rpol-build", ["--game", GAME_NAME, "convert"]),
    ("14-build", "rpol-build", ["--game", GAME_NAME, "build"]),
]


def shown(program, words):
    return "$ " + " ".join([program] + [f'"{w}"' if " " in w else w for w in words])


def normalise(text: str, tmp: Path) -> str:
    """Replace values that change from run to run (the temporary folder, times, the browser profile folder)."""
    text = text.replace(str(tmp / "work") + "/", "").replace(str(tmp / "work"), ".")
    text = text.replace(str(tmp / "config" / "cookie.txt"), "~/.config/rpol-scrape/cookie.txt")
    text = text.replace(str(tmp), "<tmp>")
    text = re.sub(r"/home/[^/\s]+/\.var/app/com\.google\.Chrome/[^\s]+", "~/.config/rpol-scrape/browser-profile", text)
    text = re.sub(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?[+-]\d\d:\d\d", "2026-06-15T12:00:00+00:00", text)
    text = re.sub(r"mean [\d.]+ s per page", "mean 2.0 s per page", text)  # the measured mean varies a little
    return text.rstrip() + "\n"


def run(cmd, env, cwd, stdin=None):
    p = subprocess.run(cmd, env=env, cwd=cwd, input=stdin, capture_output=True, text=True)
    return p.returncode, (p.stdout + p.stderr)


def login_step(tmp: Path, env: dict, work: Path) -> str:
    """The real `rpol-scrape login`, in a headless browser with a new profile; a script plays the person who
    clicks the demo site's login link. Returns the transcript text."""
    sys.path.insert(0, str(ROOT / "src"))
    from rpol_scrape import login as lg
    import websocket
    cmd, _ = lg.find_chrome()
    if cmd[:2] == ["flatpak", "run"]:  # inside the sandbox only ~/.var/app/<id> is writable
        profile = Path.home() / ".var/app/com.google.Chrome" / f"rpol-demo-profile-{os.getpid()}"
    else:
        profile = tmp / "browser-profile"
    cookie = tmp / "config" / "cookie.txt"
    assert str(cookie).startswith(str(tmp)) and str(profile) != str(Path.home() / ".config/rpol-scrape/browser-profile")
    e = dict(env, RPOL_CHROME=" ".join(cmd + ["--headless=new", "--no-sandbox", "--disable-gpu"]))
    args = [str(BIN / "rpol-scrape"), "--cookie-file", str(cookie), "login", "--profile", str(profile)]
    p = subprocess.Popen(args, env=e, cwd=work, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, bufsize=0)
    out = ""
    try:
        while not out.endswith("quit): "):
            ch = p.stdout.read(1)
            if not ch:
                break
            out += ch
        port = None
        for _ in range(40):  # the debug port is the one on the browser's command line
            ps = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True).stdout
            m = [x for x in re.findall(r"--remote-debugging-port=(\d+)", ps) if f"user-data-dir={profile}" in
                 "".join(l for l in ps.splitlines() if f"remote-debugging-port={x}" in l)]
            if m:
                port = m[-1]
                break
            time.sleep(0.25)
        tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json"))
        page = [t for t in tabs if t["type"] == "page"][0]
        ws = websocket.create_connection(page["webSocketDebuggerUrl"])
        ws.send(json.dumps({"id": 1, "method": "Page.navigate", "params": {"url": BASE + "/demo-login"}}))
        ws.recv()
        time.sleep(2)  # the person clicks the link, then comes back to the terminal
        p.stdin.write("\n")
        out += p.communicate(timeout=60)[0]
    finally:
        subprocess.run(["pkill", "-f", f"user-data-dir={profile}"])
        shutil.rmtree(profile, ignore_errors=True)
    out = out.replace("Press Enter when you are logged in (or type q to quit): ",
                      "Press Enter when you are logged in (or type q to quit): \n")
    return shown("rpol-scrape", ["login"]) + "\n" + normalise(out, tmp)


def main(argv=None) -> int:
    a = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    a.add_argument("--login", action="store_true", help="also run `rpol-scrape login` in a headless browser")
    a.add_argument("--out", default=str(ROOT / "docs" / "_site" / "demo.html"), help="where to copy the demo wiki")
    a.add_argument("--transcripts", default=str(TRANSCRIPTS), help="folder for the transcripts")
    args = a.parse_args(argv)

    tmp = Path(tempfile.mkdtemp(prefix="rpol-demo-"))
    work, cfgdir = tmp / "work", tmp / "config"
    work.mkdir()
    cfgdir.mkdir(mode=0o700)
    cookie = cfgdir / "cookie.txt"
    server = demo_site.make_server(PORT)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    env = {k: v for k, v in os.environ.items() if not k.startswith("RPOL_")}
    env.update(RPOL_BASE_URL=BASE, RPOL_DATA=str(work / "data"), RPOL_COOKIE_FILE=str(cookie))
    assert str(cookie).startswith(str(tmp)) and str(work).startswith(str(tmp))  # nothing of the user's is touched
    out_dir = Path(args.transcripts)
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        if args.login:
            (out_dir / "01-login.txt").write_text(login_step(tmp, env, work), encoding="utf8")
            assert cookie.exists()
        else:
            cookie.write_text("uid=demo; read=demo\n")
            cookie.chmod(0o600)
        for name, program, words in WALKTHROUGH:
            extra = ["--cookie-file", str(cookie)] if program == "rpol-scrape" else []
            code, text = run([str(BIN / program)] + extra + words, env, work)
            if code != 0:
                print(f"{name} failed with exit code {code}:\n{text}", file=sys.stderr)
                return 1
            (out_dir / f"{name}.txt").write_text(shown(program, words) + "\n" + normalise(text, tmp), encoding="utf8")
        built = next((work / "data" / "out").glob("*/*.html"))
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(built, args.out)
        print(f"wrote {len(WALKTHROUGH) + int(args.login)} transcripts to {out_dir} and the demo wiki to {args.out}")
    finally:
        server.shutdown()
        shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
