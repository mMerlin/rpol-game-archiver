"""GET-only URL allowlist. The scraper never submits forms or follows state-changing links."""
import re
from urllib.parse import urlparse

DEFAULT_BASE = "https://rpol.net"
_ALLOWED = [
    r"^/$",
    r"^/game\.php$",
    r"^/display\.cgi$",
    r"^/private\.cgi$",
    r"^/gameinfo\.php$",
    r"^/usermodules/(profile|diceroller)\.cgi$",
    r"^/message\.cgi$",  # GET opens the edit/quote form only; never POST it
]
# markread=1 is a GET link that marks everything read for the account: never follow it
# delete links remove threads; download links are never needed (the HTML views are scraped)
_DENIED_QUERY = [r"specialaction=logout", r"(^|&)delete", r"action=delete", r"(^|&)markread", r"download"]
_DENIED_PATH = [r"download", r"delete"]


def forbidden(url: str) -> bool:
    """True for a URL that names a state-changing or download action, whatever its host."""
    u = urlparse(url)
    return any(re.search(p, u.query, re.I) for p in _DENIED_QUERY) \
        or any(re.search(p, u.path, re.I) for p in _DENIED_PATH) or u.path == "/login.cgi"


def is_allowed(url: str, base: str = DEFAULT_BASE) -> bool:
    """True only for GET-safe pages on exactly the base origin (scheme, host, port)."""
    u, b = urlparse(url), urlparse(base)
    if (u.scheme, u.hostname, u.port) != (b.scheme, b.hostname, b.port):
        return False
    if forbidden(url):
        return False
    return any(re.search(p, u.path) for p in _ALLOWED)


# ---- images: any http(s) host, but only plain GETs of public addresses ----
import ipaddress

_FURNITURE = re.compile(r"^/(images|css|js|style|styles|fonts)/", re.I)


def is_furniture(url: str, base: str = DEFAULT_BASE) -> bool:
    """Site decoration (logos, icons, dividers): same-site images under /images/ and the like."""
    u, b = urlparse(url), urlparse(base)
    return u.hostname == b.hostname and bool(_FURNITURE.match(u.path))


def private_host(host: str | None) -> bool:
    """True for a host that must never be requested for an image: localhost, a private,
    loopback or link-local address, or a bare internal name."""
    if not host:
        return True
    h = host.lower().rstrip(".")
    if h == "localhost" or h.endswith((".localhost", ".local", ".internal", ".lan", ".home", ".corp")):
        return True
    try:
        ip = ipaddress.ip_address(h)
    except ValueError:
        return "." not in h  # a dotless name is an internal one
    return not ip.is_global


def is_allowed_image(url: str, base: str = DEFAULT_BASE) -> bool:
    """An image address that may be fetched: the site's own origin (any path but furniture), or any
    other public http(s) host on the standard ports. No credentials, no state-changing words."""
    u, b = urlparse(url), urlparse(base)
    if u.scheme not in ("http", "https") or u.username or u.password or forbidden(url):
        return False
    if (u.scheme, u.hostname, u.port) == (b.scheme, b.hostname, b.port):
        return not _FURNITURE.match(u.path)
    try:
        port = u.port
    except ValueError:
        return False
    return port in (None, 80, 443) and not private_host(u.hostname)
