"""Where each kind of page goes. Identity is the ids in the manifest; paths are for people."""
import hashlib
import re
from pathlib import Path
from urllib.parse import unquote, urlparse

from .store import slug

ACCOUNT = "account"
GAME = "game"


def scope(kind: str) -> str:
    return ACCOUNT if kind == "account-home" else GAME


def thread_folder(base: Path | None, task) -> str:
    """`threads/<scope>/<ti>-<title-slug>`. An existing `<ti>-*` folder always wins (slugs are chosen once)."""
    ti, scope_name = task.ids["ti"], task.ids["scope"]
    parent = f"threads/{scope_name}"
    if base is not None and (Path(base) / parent).is_dir():
        hits = sorted(p.name for p in (Path(base) / parent).iterdir()
                      if p.is_dir() and (p.name == ti or p.name.startswith(ti + "-")))
        if hits:
            return f"{parent}/{hits[0]}"
    s = slug(task.ids.get("title"))
    return f"{parent}/{ti}-{s}" if s else f"{parent}/{ti}"


_FIXED_PAGES = {"game-info": "game-info", "cast": "cast", "my-character": "my-character",
                "dice-roller": "dice-roller", "scratchpad": "scratchpad"}


def _labelled(base: Path | None, folder: str, prefix: str, ident: str, title: str | None,
              existing_only: bool = False) -> str | None:
    """`<folder>/<prefix>-<id>-<label>.html`. An existing `<prefix>-<id>-*` file wins (labels are chosen once)."""
    if base is not None and (Path(base) / folder).is_dir():
        hits = sorted(p.name for p in (Path(base) / folder).iterdir()
                      if p.name == f"{prefix}-{ident}.html" or p.name.startswith(f"{prefix}-{ident}-"))
        hits = [h for h in hits if "@" not in h]
        if hits:
            return f"{folder}/{hits[0]}"
    if existing_only:
        return None
    s = slug(title)
    return f"{folder}/{prefix}-{ident}-{s}.html" if s else f"{folder}/{prefix}-{ident}.html"


def _character_file(base: Path | None, kind: str, ci: str, title: str | None) -> str:
    """Description and info files of one character share a label: the one already on disk for
    either kind wins, so the two files of a character always have the same name."""
    other = "character-info" if kind == "character-desc" else "character-desc"
    own = _labelled(base, "pages", kind, ci, None, existing_only=True)
    if own:
        return own
    theirs = _labelled(base, "pages", other, ci, None, existing_only=True)
    if theirs:
        return f"pages/{kind}" + theirs[len(f"pages/{other}"):]
    return _labelled(base, "pages", kind, ci, title)


def relpath(task, stamp: str, base: Path | None = None) -> str:
    if task.kind == "account-home":
        return f"home-{stamp}.html"
    if task.kind in ("public-list", "private-list"):
        return f"lists/{task.kind.split('-')[0]}-p{int(task.ids.get('page', 1)):03d}.html"
    if task.kind == "thread-page":
        name = "all.html" if task.ids.get("mode") == "all" else f"p{int(task.ids['page']):03d}.html"
        return f"{thread_folder(base, task)}/{name}"
    if task.kind == "group-filter":
        return "pages/group-filter.html"
    if task.kind in _FIXED_PAGES:
        return f"pages/{_FIXED_PAGES[task.kind]}.html"
    if task.kind in ("character-desc", "character-info"):
        return _character_file(base, task.kind, task.ids["ci"], task.ids.get("title"))
    if task.kind == "map":
        return _labelled(base, "pages", "map", task.ids.get("gamemap") or "main", task.ids.get("title"))
    if task.kind == "image":
        u = urlparse(task.url)
        stem = slug(Path(unquote(u.path)).stem) or "image"
        ext = Path(u.path).suffix.lower()
        ext = ext if re.fullmatch(r"\.[a-z0-9]{1,5}", ext) else ""
        return f"images/{slug(u.hostname) or 'host'}/{hashlib.sha256(task.key.encode()).hexdigest()[:10]}-{stem[:50]}{ext}"
    if task.kind == "rolls":
        return f"pages/rolls-{task.ids.get('ci') or 'x'}-{task.ids.get('timestamp') or 'x'}.html"
    return "pages/other-" + hashlib.sha256(task.key.encode()).hexdigest()[:8] + ".html"
