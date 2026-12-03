"""`rpol-scrape login`: open a dedicated Chrome profile, let the user log in, save the cookie file.

Cookie values are never printed. The browser is only driven through its local debug port.
"""
import json
import os
import shlex
import shutil
import socket
import subprocess
import time
import urllib.request
from urllib.parse import urlparse
from pathlib import Path

REQUIRED = ("uid", "read")


class LoginError(Exception):
    pass


def find_chrome(env=None, which=shutil.which, run=subprocess.run) -> tuple[list[str], Path]:
    """(command prefix, default profile dir). RPOL_CHROME overrides detection."""
    env = os.environ if env is None else env
    home = Path.home()
    if env.get("RPOL_CHROME"):
        return shlex.split(env["RPOL_CHROME"]), home / ".config/rpol-scrape/browser-profile"
    if which("flatpak"):
        r = run(["flatpak", "info", "com.google.Chrome"], capture_output=True)
        if r.returncode == 0:  # inside the sandbox, only ~/.var/app/<id> is writable
            return (["flatpak", "run", "com.google.Chrome"],
                    home / ".var/app/com.google.Chrome/rpol-scrape-profile")
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome"):
        if which(name):
            return [name], home / ".config/rpol-scrape/browser-profile"
    raise LoginError("no Chrome or Chromium found; set RPOL_CHROME to its command")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def debug_version(port: int, timeout=2.0) -> dict | None:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=timeout) as r:
            return json.load(r)
    except Exception:
        return None


def launch(cmd: list[str], profile: Path, port: int, url: str):
    profile.mkdir(parents=True, exist_ok=True)
    profile.chmod(0o700)
    args = cmd + [f"--user-data-dir={profile}", f"--remote-debugging-port={port}",
                  "--remote-debugging-address=127.0.0.1", "--no-first-run",
                  "--no-default-browser-check", url]
    return subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True)


def wait_for_debug(port: int, seconds=30, sleep=time.sleep) -> dict:
    for _ in range(int(seconds * 4)):
        v = debug_version(port)
        if v:
            return v
        sleep(0.25)
    raise LoginError(f"the browser did not open a debug port on {port}")


def read_cookies(ws_url: str) -> list[dict]:
    import websocket  # imported here so the other commands do not need it
    ws = websocket.create_connection(ws_url, timeout=10)
    try:
        ws.send(json.dumps({"id": 1, "method": "Storage.getCookies"}))
        while True:
            msg = json.loads(ws.recv())
            if msg.get("id") == 1:
                return msg["result"]["cookies"]
    finally:
        ws.close()


def pick_cookies(cookies: list[dict], domain="rpol.net") -> dict:
    """The needed cookies for the site, newest domain match first. Missing names are simply absent."""
    jar = {}
    for c in cookies:
        d = c.get("domain", "").lstrip(".")
        if (d == domain or d.endswith("." + domain)) and c["name"] in REQUIRED:
            jar[c["name"]] = c["value"]
    return jar


def write_cookie_file(path: Path, jar: dict, user_agent: str | None = None):
    """Directory 700, file 600, atomic. Holds only the cookies the scraper sends."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.parent.chmod(0o700)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write("; ".join(f"{n}={jar[n]}" for n in REQUIRED if n in jar) + "\n")
    os.replace(tmp, path)
    if user_agent:
        (path.parent / "user-agent.txt").write_text(user_agent + "\n")


def check_logged_in(base_url: str, jar: dict, user_agent: str) -> bool:
    """One GET of the home page with the captured cookies; True if the logged-in marker is present."""
    import requests
    from .client import LOGGED_IN_MARKER
    r = requests.get(base_url + "/", cookies=jar, headers={"User-Agent": user_agent},
                     timeout=30, allow_redirects=False)
    return r.status_code == 200 and LOGGED_IN_MARKER in r.content


def login(cfg, *, port=None, chrome=None, close=False, ask=input, log=print,
          launch_fn=launch, version_fn=wait_for_debug) -> int:
    """Interactive flow. Returns 0 when a verified cookie file was written."""
    proc = None
    if port and debug_version(port):
        log(f"using the browser already listening on port {port}")
    else:
        cmd, profile = chrome or find_chrome()
        port = port or free_port()
        log(f"opening a separate Chrome profile at {profile}")
        proc = launch_fn(cmd, profile, port, cfg.base_url + "/")
    version = version_fn(port)
    ua = version.get("User-Agent") or cfg.user_agent
    log("Log in to rpol.net in that browser window (leave it open), then come back here.")
    while True:
        try:
            answer = ask("Press Enter when you are logged in (or type q to quit): ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            log("\nno input; stopping. Nothing was written.")
            return 1
        if answer == "q":
            return 1
        jar = pick_cookies(read_cookies(version["webSocketDebuggerUrl"]), domain=urlparse(cfg.base_url).hostname)
        missing = [n for n in REQUIRED if n not in jar]
        if missing:
            log(f"not logged in yet (no {', '.join(missing)} cookie found).")
            continue
        if not check_logged_in(cfg.base_url, jar, ua):
            log("the cookies were found but the site does not treat them as logged in; try again.")
            continue
        write_cookie_file(cfg.cookie_file, jar, ua)
        log(f"cookie file written: {cfg.cookie_file} (mode 600); values are not shown.")
        break
    if close and proc is not None:
        proc.terminate()
    else:
        log("The browser can stay open; the server keeps your session after it closes.")
    return 0
