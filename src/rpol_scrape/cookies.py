"""Cookie header handling. Values are never printed or logged."""

SENT = ("uid", "read")  # cookies the scraper sends; see docs/history/scraper-design.md section 3


def parse(header: str) -> dict:
    jar = {}
    for part in header.strip().split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            jar[k.strip()] = v.strip()
    return jar


def header_for(jar: dict, names=SENT) -> str:
    missing = [n for n in names if n not in jar]
    if missing:
        raise KeyError(f"cookie file lacks: {', '.join(missing)}")
    return "; ".join(f"{n}={jar[n]}" for n in names)
