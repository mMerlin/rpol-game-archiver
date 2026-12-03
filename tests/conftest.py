import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from rpol_scrape.config import Config

LOGOUT = '<a href="/login.cgi?specialaction=logout">Log out</a>'


class FakeSite:
    """Local stand-in for rpol.net. Serves logged-in pages when cookie uid=U is sent."""

    def __init__(self):
        self.requests = []  # (path_with_query, cookie header)
        self.overrides = {}  # path_with_query -> (status, body bytes)
        self.binaries = {}  # path_with_query -> (content type, body bytes), served without the login check
        self.pages = {
            "/": f"<html><title>RolePlay onLine! Welcome</title>{LOGOUT}</html>",
            "/game.php?gi=1": f"<html><title>RPoL: Test Game!</title>{LOGOUT} threads</html>",
            "/private.cgi?gi=1": f"<html>{LOGOUT} private</html>",
        }
        self.logged_in = True
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                cookie = self.headers.get("Cookie", "")
                outer.requests.append((self.path, cookie))
                if self.path in outer.binaries:
                    ctype, body = outer.binaries[self.path]
                    self.send_response(200)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if self.path in outer.overrides:
                    status, body = outer.overrides[self.path]
                else:
                    page = outer.pages.get(self.path)
                    status, body = (200, page.encode()) if page else (404, b"nope")
                    if status == 200 and not (outer.logged_in and "uid=U" in cookie):
                        body = b"<html>Log In</html>"
                self.send_response(status)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()

    def paths(self):
        return [p for p, _ in self.requests]


@pytest.fixture
def site():
    s = FakeSite()
    yield s
    s.server.shutdown()
    s.server.server_close()


@pytest.fixture
def cfg(tmp_path, site):
    return Config(game="1", data_dir=tmp_path / "data", cookie_file=tmp_path / "cookie.txt",
                  delay=0, backoff=(), base_url=site.url)


@pytest.fixture
def jar():
    return {"uid": "U", "read": "R"}


@pytest.fixture(autouse=True)
def hermetic(tmp_path, monkeypatch):
    """No test may read the real cookie file, write to ./data, or reach any non-loopback host."""
    import socket
    monkeypatch.setenv("RPOL_COOKIE_FILE", str(tmp_path / "env-cookie.txt"))
    monkeypatch.setenv("RPOL_DATA", str(tmp_path / "env-data"))
    for var in ("RPOL_GAME", "RPOL_UA", "RPOL_CHROME"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.chdir(tmp_path)
    real = socket.socket.connect

    def guarded(self, address):
        host = address[0] if isinstance(address, tuple) else address
        if host not in ("127.0.0.1", "localhost", "::1"):
            raise AssertionError(f"test tried to reach {host}")
        return real(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded)
