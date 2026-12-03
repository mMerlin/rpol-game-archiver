"""Run configuration. No game, user or character name is hard-coded anywhere."""
import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

DEFAULT_BASE = "https://rpol.net"
# Must match the browser that logged in (see docs/history/scraper-design.md section 3).
DEFAULT_UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/157.0.0.0 Safari/537.36")
DEFAULT_COOKIE_FILE = Path.home() / ".config/rpol-scrape/cookie.txt"
USER_AGENT_FILE = "user-agent.txt"


class ConfigError(Exception):
    pass


def validate_base_url(url: str) -> str:
    """HTTPS rpol.net, or plain HTTP on loopback (for tests against a fake server)."""
    u = urlparse(url)
    if url == DEFAULT_BASE:
        return url
    if u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost"):
        return url
    raise ConfigError(f"base url not allowed: {url}")


@dataclass
class Config:
    game: str = ""  # empty is allowed for account-level commands (games, login)
    data_dir: Path = Path("data")
    cookie_file: Path = DEFAULT_COOKIE_FILE
    delay: float = 2.0
    backoff: tuple = (30, 60, 120)  # seconds to wait after HTTP 429, per retry
    base_url: str = DEFAULT_BASE
    user_agent: str = DEFAULT_UA
    game_name: str | None = None  # override for the game folder slug
    max_consecutive_failures: int = 3
    timeout: float = 30.0

    def __post_init__(self):
        self.game = str(self.game or "").strip()
        if self.game and not self.game.isdigit():
            raise ConfigError(f"game id must be digits, got {self.game!r}")
        self.data_dir = Path(self.data_dir)
        self.cookie_file = Path(self.cookie_file)
        validate_base_url(self.base_url)

    def require_game(self) -> str:
        if not self.game:
            raise ConfigError("no game chosen: use --game <id or name>, or run `rpol-scrape games`")
        return self.game

    @property
    def raw_root(self) -> Path:
        return self.data_dir / "raw"

    @property
    def stop_file(self) -> Path:
        return self.data_dir / "STOP"


def from_env(game=None, **overrides) -> Config:
    """Build a Config from arguments, falling back to RPOL_* environment variables."""
    env = os.environ
    kw = {"game": (game or "").strip()}
    if env.get("RPOL_DATA"):
        kw["data_dir"] = env["RPOL_DATA"]
    if env.get("RPOL_COOKIE_FILE"):
        kw["cookie_file"] = env["RPOL_COOKIE_FILE"]
    if env.get("RPOL_UA"):
        kw["user_agent"] = env["RPOL_UA"]
    if env.get("RPOL_BASE_URL"):  # only rpol.net or a loopback address is accepted (the demo and tests use loopback)
        kw["base_url"] = env["RPOL_BASE_URL"].rstrip("/")
    kw.update({k: v for k, v in overrides.items() if v is not None})
    cfg = Config(**kw)
    ua_file = cfg.cookie_file.parent / USER_AGENT_FILE
    if "user_agent" not in kw and ua_file.exists():  # written by `login`: matches the logged-in browser
        cfg.user_agent = ua_file.read_text().strip() or cfg.user_agent
    return cfg
