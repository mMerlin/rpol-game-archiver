"""RPoL archive scraper (stage 1 collect, stage 2 parse). See docs/dev/ and docs/history/ (the documentation wiki)."""
from importlib import metadata

try:
    __version__ = metadata.version("rpol-game-archiver")
except metadata.PackageNotFoundError:  # run from a source tree that was never installed
    __version__ = "0+unknown"
