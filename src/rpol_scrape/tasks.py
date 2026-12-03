"""Task: one page to fetch. Kept separate so discovery and planning do not import each other."""
from dataclasses import dataclass, field

from .store import canonical_key


@dataclass
class Task:
    kind: str
    url: str
    key: str
    ids: dict = field(default_factory=dict)


def make_task(kind: str, url: str, **ids) -> Task:
    return Task(kind, url, canonical_key(url), ids)
