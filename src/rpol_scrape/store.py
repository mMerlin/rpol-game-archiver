"""Raw store: atomic page files plus an append-only manifest. See docs/history/scraper-implementation-plan.md 2 and 2a."""
import hashlib
import json
import os
import re
import unicodedata
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse


def slug(text: str | None, maxlen: int = 40) -> str:
    """Filesystem-safe label. Identity lives in ids, never in the slug."""
    if not text:
        return ""
    t = unicodedata.normalize("NFKD", text)
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    t = re.sub(r"[^a-z0-9]+", "-", t).strip("-")
    if len(t) > maxlen:
        cut = t[:maxlen]
        # cut at a word boundary when that does not discard most of the text
        if "-" in cut and cut.rfind("-") >= maxlen // 2:
            cut = cut[: cut.rfind("-")]
        t = cut.strip("-")
    return t


def canonical_key(url: str) -> str:
    """Path plus sorted query, without the opaque `date` and `timestamp` parameters (the rolls page
    has a timestamp that differs on every link to what is the same page)."""
    u = urlparse(url)
    q = sorted((k, v) for k, v in parse_qsl(u.query, keep_blank_values=True) if k not in ("date", "timestamp"))
    return u.path + ("?" + urlencode(q) if q else "")


def sha256(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def find_game_dir(raw_root: Path, gi: str) -> Path | None:
    """Existing `<gi>` or `<gi>-<slug>` folder; the slug is never used for identity."""
    if not gi or not raw_root.is_dir():
        return None
    hits = sorted(p for p in raw_root.iterdir()
                  if p.is_dir() and (p.name == gi or p.name.startswith(gi + "-")))
    if len(hits) > 1:
        raise RuntimeError(f"several folders for game {gi}: {[p.name for p in hits]}")
    return hits[0] if hits else None


def create_game_dir(raw_root: Path, gi: str, name: str | None) -> Path:
    s = slug(name)
    d = raw_root / (f"{gi}-{s}" if s else gi)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _atomic_write(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


class Store:
    """One folder with a manifest.jsonl. Used for a game folder and for `_account`."""

    def __init__(self, base: Path):
        self.base = Path(base)
        self.manifest_path = self.base / "manifest.jsonl"

    # ---- manifest ----
    def entries(self) -> list[dict]:
        """All manifest lines in order. Lines that do not parse (a torn final write) are skipped."""
        if not self.manifest_path.exists():
            return []
        out = []
        for line in self.manifest_path.read_text(encoding="utf8", errors="replace").splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if isinstance(e, dict) and "key" in e:
                out.append(e)
        return out

    def latest(self) -> dict:
        """key -> last entry. The last line for a key wins. An entry whose saved file is gone (deleted
        by hand, say) counts as superseded, so the page is fetched again instead of crashing the run."""
        out = {}
        for e in self.entries():
            if e.get("status") == 200 and e.get("file") and not (self.base / e["file"]).exists():
                e = {**e, "status": "superseded", "note": "file missing"}
            out[e["key"]] = e
        return out

    def missing_files(self) -> list:
        """Keys whose latest entry points to a file that no longer exists."""
        return [k for k, e in self.latest().items() if e.get("note") == "file missing"]

    def append(self, entry: dict):
        self.base.mkdir(parents=True, exist_ok=True)
        line = json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n"
        prefix = ""
        if self.manifest_path.exists() and self.manifest_path.stat().st_size:
            with open(self.manifest_path, "rb") as f:
                f.seek(-1, os.SEEK_END)
                if f.read(1) != b"\n":  # torn last line: start a fresh one
                    prefix = "\n"
        with open(self.manifest_path, "a", encoding="utf8") as f:
            f.write(prefix + line)
            f.flush()
            os.fsync(f.fileno())

    # ---- files ----
    def save_file(self, relpath: str, body: bytes, stamp: str) -> str:
        """Write atomically. A changed refetch keeps the old file as `<name>@<stamp><ext>`."""
        path = self.base / relpath
        if path.exists():
            old = path.read_bytes()
            if old == body:
                return sha256(body)
            n, keep = 0, path.with_name(f"{path.stem}@{stamp}{path.suffix}")
            while keep.exists():
                n += 1
                keep = path.with_name(f"{path.stem}@{stamp}-{n}{path.suffix}")
            os.replace(path, keep)
        _atomic_write(path, body)
        return sha256(body)

    def read_file(self, relpath: str) -> bytes:
        return (self.base / relpath).read_bytes()

    def record(self, task, status: int, fetched: str, *, relpath=None, body=None,
               parent=None, title=None, note=None, stamp=None, elapsed=None):
        """Save the page (when there is one) and then append its manifest line."""
        entry = {"key": task.key, "url": task.url, "kind": task.kind, "ids": task.ids,
                 "status": status, "fetched": fetched}
        if body is not None and relpath:
            entry["sha256"] = self.save_file(relpath, body, stamp or fetched)
            entry["file"], entry["bytes"] = relpath, len(body)
        for k, v in (("parent", parent), ("title", title), ("note", note), ("elapsed", elapsed)):
            if v is not None:
                entry[k] = v
        self.append(entry)
        return entry
