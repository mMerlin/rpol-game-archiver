"""The only code that touches the network: allowlist, pacing, back-off, login check."""
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

import requests

from . import safety

LOGGED_IN_MARKER = b"specialaction=logout"
# Popup pages (such as the dice rolls window) have none of the site's menu, so no logout link.
# For those, a logged-out session is recognised by a password field (the login form) instead.
LOGIN_FORM_MARKERS = (b"type='password'", b'type="password"', b"type=password")


class LoginExpired(Exception):
    """A page came back without the logged-in marker; the cookie needs refreshing."""


class RateLimited(Exception):
    """HTTP 429 persisted through every back-off wait."""


@dataclass
class FetchResult:
    url: str
    status: int  # 0 for network errors
    body: bytes | None = None
    error: str | None = None
    elapsed: float = 0.0  # seconds for the last request, including the wait for the response body
    content_type: str = ""


class Client:
    def __init__(self, cfg, jar: dict, session=None, sleep=time.sleep, clock=time.monotonic):
        self.cfg, self._sleep, self._clock = cfg, sleep, clock
        self._last = None
        self.requests_made = 0
        self.session = session or requests.Session()
        self.session.headers["User-Agent"] = cfg.user_agent
        domain = urlparse(cfg.base_url).hostname
        # a cookie jar (not a raw header) so server updates, such as `read`, flow back
        for name, value in jar.items():
            self.session.cookies.set(name, value, domain=domain, path="/")

    def _pace(self):
        if self._last is not None:
            wait = self.cfg.delay - (self._clock() - self._last)
            if wait > 0:
                self._sleep(wait)

    MAX_IMAGE_BYTES = 25 * 1024 * 1024
    MAX_REDIRECTS = 3

    def fetch_image(self, url: str) -> FetchResult:
        """GET an image. Unlike `fetch` this may go to other public hosts (the cookie jar only sends
        the site's cookies to the site), skips the logged-in check, follows a few redirects (each
        one re-checked), and accepts only an image content type of reasonable size."""
        base = self.cfg.base_url
        for _ in range(self.MAX_REDIRECTS + 1):
            if not safety.is_allowed_image(url, base):
                return FetchResult(url, 0, error="address not allowed")
            if urlparse(url).hostname != urlparse(base).hostname and self._resolves_private(urlparse(url).hostname):
                return FetchResult(url, 0, error="host resolves to a private address")
            self._pace()
            started = self._clock()
            try:
                r = self.session.get(url, timeout=self.cfg.timeout, allow_redirects=False, stream=True)
            except requests.RequestException as e:
                self._last = self._clock()
                self.requests_made += 1
                return FetchResult(url, 0, error=type(e).__name__)
            self._last = self._clock()
            self.requests_made += 1
            try:
                if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("Location"):
                    url = urljoin(url, r.headers["Location"])
                    continue
                if r.status_code == 429:
                    raise RateLimited(url)
                if r.status_code != 200:
                    return FetchResult(url, r.status_code, error=f"http {r.status_code}")
                ctype = r.headers.get("Content-Type", "").split(";")[0].strip().lower()
                if not ctype.startswith("image/"):
                    return FetchResult(url, 415, error=f"not an image ({ctype or 'no content type'})")
                body = b""
                for chunk in r.iter_content(65536):
                    body += chunk
                    if len(body) > self.MAX_IMAGE_BYTES:
                        return FetchResult(url, 413, error="image too large")
                return FetchResult(url, 200, body=body, elapsed=round(self._clock() - started, 3), content_type=ctype)
            finally:
                r.close()
        return FetchResult(url, 0, error="too many redirects")

    @staticmethod
    def _resolves_private(host: str) -> bool:
        """True if the name resolves to any non-public address (so a public-looking name cannot reach the LAN)."""
        import ipaddress
        import socket
        try:
            infos = socket.getaddrinfo(host, None)
        except OSError:
            return False  # unresolvable: the request itself will fail
        return any(not ipaddress.ip_address(i[4][0].split("%")[0]).is_global for i in infos)

    def fetch(self, url: str, popup: bool = False) -> FetchResult:
        if not safety.is_allowed(url, self.cfg.base_url):
            raise ValueError(f"refusing to request a URL outside the allowlist: {url}")
        waits = list(self.cfg.backoff)
        while True:
            self._pace()
            started = self._clock()
            try:
                r = self.session.get(url, timeout=self.cfg.timeout, allow_redirects=False)
            except requests.RequestException as e:
                self._last = self._clock()
                self.requests_made += 1
                return FetchResult(url, 0, error=type(e).__name__)
            self._last = self._clock()
            self.requests_made += 1
            if r.status_code == 429:
                if not waits:
                    raise RateLimited(url)
                self._sleep(waits.pop(0))
                continue
            if r.status_code != 200:
                return FetchResult(url, r.status_code, error=f"http {r.status_code}")
            if popup:
                if not r.content.strip() or any(m in r.content.lower() for m in LOGIN_FORM_MARKERS):
                    raise LoginExpired(url)
            elif LOGGED_IN_MARKER not in r.content:
                raise LoginExpired(url)
            return FetchResult(url, 200, body=r.content, elapsed=round(self._last - started, 3))
