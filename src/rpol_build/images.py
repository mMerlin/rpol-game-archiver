"""Saved images embedded in the wiki as base64 image tiddlers, within limits (design decision 10).

An image is embedded the first time the build uses it, if it was saved, its file is there, and it fits the
limits: bytes per image, total bytes, and number of images. Anything else keeps its original address and is
listed with the reason. Use order is the build's own order, so the result is deterministic."""
import base64
from pathlib import Path

from . import records

MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif",
        ".webp": "image/webp", ".svg": "image/svg+xml", ".bmp": "image/bmp", ".ico": "image/x-icon"}
DEFAULT_MAX_BYTES = 2 * 1024 * 1024
DEFAULT_BUDGET = 50 * 1024 * 1024
DEFAULT_MAX_COUNT = 2000


def image_title(gi: str, file: str) -> str:
    return f"{gi}/img/{Path(file).name}"  # saved names carry a hash of the address, so they are unique


class ImageBox:
    def __init__(self, gi: str, bdir: Path, raw_dir: Path, max_bytes=DEFAULT_MAX_BYTES, budget=DEFAULT_BUDGET,
                 max_count=DEFAULT_MAX_COUNT, enabled=True):
        self.gi, self.raw = str(gi), raw_dir
        self.max_bytes, self.budget, self.max_count, self.enabled = max_bytes, budget, max_count, enabled
        self.saved = {r["url"]: r for r in records.read_jsonl(bdir / "images.jsonl")}
        self.embedded = {}  # url -> (title, mime, bytes)
        self.left_out = {}  # url -> reason
        self.total = 0

    def use(self, url: str):
        """(title, mime) if the image is embedded, else None (the reason is recorded)."""
        if url in self.embedded:
            return self.embedded[url][:2]
        if url in self.left_out:
            return None
        reason = self._decide(url)
        if reason:
            self.left_out[url] = reason
            return None
        r = self.saved[url]
        mime = MIME[Path(r["file"]).suffix.lower()]
        size = (self.raw / r["file"]).stat().st_size
        self.embedded[url] = (image_title(self.gi, r["file"]), mime, size)
        self.total += size
        return self.embedded[url][:2]

    def _decide(self, url: str) -> str:
        if not self.enabled:
            return "images not embedded (--no-images)"
        r = self.saved.get(url)
        if r is None:
            return "not saved by the scraper"
        if r.get("status") != 200 or not r.get("file"):
            return f"failed when saved ({r.get('note') or r.get('status')})"
        path = self.raw / r["file"]
        if not path.exists():
            return f"saved file missing: {r['file']}"
        if Path(r["file"]).suffix.lower() not in MIME:
            return f"unknown image type: {Path(r['file']).suffix}"
        size = path.stat().st_size
        if size > self.max_bytes:
            return f"over the per-image limit ({size} > {self.max_bytes} bytes)"
        if self.total + size > self.budget:
            return f"over the total budget ({self.total + size} > {self.budget} bytes)"
        if len(self.embedded) >= self.max_count:
            return f"over the image count limit ({self.max_count})"
        return ""

    def tiddlers(self) -> list:
        out = []
        for url, (title, mime, _size) in sorted(self.embedded.items(), key=lambda kv: kv[1][0]):
            data = (self.raw / self.saved[url]["file"]).read_bytes()
            out.append({"title": title, "type": mime, "tags": "rpol-image", "game": self.gi, "source-url": url,
                        "text": base64.b64encode(data).decode("ascii")})
        return out

    def report(self) -> dict:
        return {"embedded": len(self.embedded), "embedded_bytes": self.total,
                "limits": {"max_bytes": self.max_bytes, "budget": self.budget, "max_count": self.max_count},
                "left_out": [{"url": u, "reason": r} for u, r in sorted(self.left_out.items())]}
