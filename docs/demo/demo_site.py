"""An invented RPoL-like site on the loopback address, for the demo and the screenshots.

It serves one made-up game ("The Lantern Road") in the page structure the scraper reads, so the real `rpol-scrape`
and `rpol-build` can be run against it with RPOL_BASE_URL=http://127.0.0.1:<port>. Nothing here is real RPoL
content: names, text and images are all invented for this project. Pages are served only to a client that sends the
cookie `uid=demo` (set by visiting /demo-login in a browser; the real login happens on rpol.net itself).

    python3 docs/demo/demo_site.py [port]        # serves until stopped (default port 8765)
"""
import re
import struct
import sys
import threading
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

GI = "7001"
GAME = "The Lantern Road"
ME = "11"  # the viewer's character id
LOGOUT = "<a href='/login.cgi?specialaction=logout'>Logout</a>"

CHARACTERS = {  # ci: (name, role, tagline, portrait colour)
    "10": ("Narrator", "GM", "Keeper of the road", (90, 90, 140)),
    "11": ("Mira Vale", "player", "Lantern-bearer", (200, 140, 60)),
    "12": ("Tobin Reed", "player", "Ferryman's son", (70, 130, 160)),
    "13": ("Old Pell", "NPC", "Toll-keeper at the ford", (120, 100, 80)),
}

# (ti, title, group, starter, closed, notice, [(author ci, subject, html, source or None)])
PUBLIC = [
    ("1", "House rules for the road", "0", "10", True, True, [
        ("10", "House rules", "Welcome to <b>The Lantern Road</b>. Please post at least once a week, tell the GM if you "
                              "will be away, and keep out-of-character talk in the Tavern thread.", None),
        ("11", "Re: House rules", "Understood. I will post most days.", "Understood. I will post most days."),
        ("12", "Re: House rules", "Same here. <i>Thank you</i> for running this.", None),
    ]),
    ("2", "Chapter 1: Leaving Harrow", "P", "10", False, False, [
        ("10", "Dawn at the gate", "The gate of Harrow opens at dawn. A single lantern burns on the wall, and the road "
                                   "beyond is white with frost.", "The gate of Harrow opens at dawn. A single lantern burns on the wall, and the road beyond is white with frost."),
        ("11", "Re: Dawn at the gate", "Mira lifts the <i>old lantern</i> and trims the wick. <br>\"Nobody lights it for us "
                                       "now,\" she says. \"We carry our own.\"", "Mira lifts the <i>old lantern</i> and trims the wick.\n\"Nobody lights it for us now,\" she says. \"We carry our own.\""),
        ("12", "Re: Dawn at the gate", "Tobin shoulders his pack. <b>\"Then let's go before the frost melts.\"</b>", None),
        ("10", "The first mile", "The frost squeaks underfoot. Ahead, the road forks: <br>left, to the ford; <br>right, to the ferry.",
         "The frost squeaks underfoot. Ahead, the road forks:\nleft, to the ford;\nright, to the ferry."),
        ("11", "Re: The first mile", "\"The ferry,\" Mira says. \"Tobin knows the boatman.\"", "\"The ferry,\" Mira says. \"Tobin knows the boatman.\""),
        ("12", "Re: The first mile", "Tobin grins. <u>Everyone</u> knows the boatman; that is the trouble.", None),
        ("10", "The grey hour", "By mid-morning the frost has gone and the sky is the colour of old pewter. A cart rattles "
                               "past, and the driver does not look up.", "By mid-morning the frost has gone and the sky is the colour of old pewter. A cart rattles past, and the driver does not look up."),
        ("11", "Re: The grey hour", "Mira watches it go. \"Whoever that was, he was in a hurry.\"", "\"Whoever that was, he was in a hurry,\" Mira says, watching the cart go."),
    ]),
    ("3", "The ferry crossing", "P", "10", False, False, [
        ("10", "The river", "The river is wide and brown. A flat ferry waits at the landing, and a lantern hangs from its "
                           "post. <img src='/img/river.png'>", "The river is wide and brown. A flat ferry waits at the landing, and a lantern hangs from its post.\n<img src='/img/river.png'>"),
        ("12", "Re: The river", "\"Morning, Dag!\" Tobin calls. The boatman raises one hand but says nothing.", "\"Morning, Dag!\" Tobin calls. The boatman raises one hand but says nothing."),
        ("11", "Re: The river", "Mira steps aboard and sets her lantern beside the other. <i>Two lights are better than one.</i>", "Mira steps aboard and sets her lantern beside the other. <i>Two lights are better than one.</i>"),
        ("10", "Midstream", "Halfway across, the ferry slows. The current pulls hard, and Dag leans on the pole. "
                            "<a href='https://example.com/rivers'>A boatman's rule</a> says never cross after the second bell.", None),
    ]),
    ("4", "Tavern: out of character", "O", "11", False, False, [
        ("11", "Welcome", "Welcome to the out-of-character thread. Questions, schedules and jokes go here.", "Welcome to the out-of-character thread. Questions, schedules and jokes go here."),
        ("12", "Re: Welcome", "I can post most evenings, less at weekends.", "I can post most evenings, less at weekends."),
    ]),
]
PRIVATE = [  # (ti, title, [(author ci, html, source)], to)
    ("21", "Mira's secret", [
        ("11", "I have not told Tobin what the lantern really is. May I keep it that way for now?", "I have not told Tobin what the lantern really is. May I keep it that way for now?"),
        ("10", "Yes. <b>Keep it close.</b> The lantern will answer only to you.", "Yes. <b>Keep it close.</b> The lantern will answer only to you."),
    ], "Narrator"),
    ("22", "Scouting ahead", [
        ("12", "I will go ahead to the landing and look for Dag's boat.", "I will go ahead to the landing and look for Dag's boat."),
        ("11", "Take the short lantern. We will follow in an hour.", "Take the short lantern. We will follow in an hour."),
        ("10", "The landing is quiet. Dag's boat is moored, and nobody is aboard.", None),
    ], "[2] Narrator &amp; Tobin Reed"),
]


def png(colour, size=48) -> bytes:
    """A small solid-colour PNG (no image library needed). The data is stored, not compressed: compressed output
    differs between zlib builds, and the demo's transcripts show byte counts that must not depend on the machine."""
    row = b"\x00" + bytes(colour) * size
    raw = zlib.compress(row * size, 0)
    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", raw) + chunk(b"IEND", b""))


def _when(n: int) -> str:
    return f"Wed {10 + n % 12} Jun 2026<br>at {8 + n % 9:02d}:{(n * 7) % 60:02d}"


def message(n, ti, ci, subject, body, role_posts, priv=False, own=False, source=None, closed=False):
    name, role, tag, _ = CHARACTERS[ci]
    pos = n - 1 if priv else n
    mi = n - 1 if priv else n  # private threads number messages from 0 in the links
    pq = "&priv=1" if priv else ""
    links = ""
    if own:
        links = f"<li><a href='/message.cgi?gi={GI}&ti={ti}&mi={mi}&priv={'1' if priv else ''}&pos=0'>edit</a></li>"
        links += f"<li><a href='/message.cgi?action=delete&gi={GI}&ti={ti}&mi={mi}&priv={'1' if priv else ''}'>delete</a></li>"
    elif not closed or priv:
        links = f"<li><a href='/message.cgi?gi={GI}&ti={ti}&q={mi}{pq}&pos=0'>quote</a></li>"
    return f"""		<div class='message'>
			<a id='{n}'></a>
			<div class='messagedetails'>
				<span class='messageauthor'><a href="/gameinfo.php?action=viewdescription&gi={GI}&ci={ci}">{name}</a></span>
				<a class='characterportrait' href="/gameinfo.php?action=viewdescription&gi={GI}&ci={ci}"><img class='portrait-thumb' src='/img/portrait-{ci}.png'></a>
				<div class='authoringdetails'>
					<div class='characterdetails'>{role}, {role_posts} posts</div>
					<div class='charbiolines'><div class='characterbio bio1'>{tag}</div></div>
					{_when(n)}
				</div>
				<div><ul class='horizontal-list'>
					<li><a href='/message.cgi?gi={GI}&priv=1&privateto+{ci}=id'>PM</a></li>
					<li><a href='/gameinfo.php?gi={GI}&ci={ci}'>Info</a></li>
				</ul></div>
			</div>
			<div class='messagecontent'>
				<div class='messagetitle'>
					<ul class='messageheader horizontal-list right'>{links}<li>msg #{n}</li></ul>
					<h2 class='dib'>{subject}</h2>
				</div>
				<div class='cb'></div>
				<div class='messagebody' id='msg{n}'>
 {body}<br>
 <br>
				</div>
			</div>
		</div>
"""


def thread_page(ti, title, group, starter, msgs, priv=False, closed=False):
    q = f"gi={GI}&amp;ti={ti}" + (f"&amp;priv=1&amp;ci={ME}" if priv else "")
    nav = "<li>(showing entire thread)</li><li>[<a href='#bottom'>bottom</a>]</li>"
    flag = "<span class='threadclosed'>Thread closed</span>" if closed else ""
    return f"""<!doctype html><html><head><title>RPoL: {GAME}</title></head><body>{LOGOUT}
	<section class=''>
<a id='top'></a>
	<div class='threadheader'>
	<h1>{title}</h1><div class='threaddetails'>
		<span>Posted by {CHARACTERS[starter][0]}</span><span>For group {group}</span>{flag}</div></div>
		<div class='topthreadnav'><ul>{nav}</ul></div>
{''.join(msgs)}
		<div class='bottomthreadnav'><ul>{nav}</ul></div><a id='bottom'></a>
	</section></body></html>
"""


def form(text, subject=None):
    subj = f"<input name='subject' value='{subject}'>" if subject is not None else ""
    esc = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return (f"<html>{LOGOUT}<form method='post' action='message.cgi'>{subj}"
            f"<textarea id='messagetext' name='message'>{esc}</textarea></form></html>")


def list_row(i, ti, title, group, starter, replies, closed=False, notice=False, priv=False, to="", date="111"):
    cls = "odd" if i % 2 == 0 else "even"
    mark = "<span class='notice'>Notice:</span> " if notice else ""
    if priv:
        href = f"/display.cgi?gi={GI}&priv=1&ti={ti}&ci={ME}&date={date}"
        last = f"<a href=\"/display.cgi?gi={GI}&amp;ti={ti}&amp;priv=1&amp;ci={ME}&amp;date=9#bottom\"><span class='normal_text'>last</span></a>"
        details = (f"<div class=\"w-100\">private thread\tby {CHARACTERS[starter][0]} with {replies} repl{'y' if replies == 1 else 'ies'}.\n"
                   f"<div>19:30, Mon 15 Jun by <span>{CHARACTERS[starter][0]}</span></div>"
                   f"<div class=\"overflow-ellipsis\"><b>To:</b> <span title=\"x\">{to}</span></div></div>")
    else:
        href = f"/display.cgi?gi={GI}&ti={ti}&date={date}"
        last = f"<a href=\"/display.cgi?gi={GI}&amp;ti={ti}&amp;date={date}#bottom\"><span class='normal_text'>last</span></a>"
        details = (f"<div>For <span class='green'>group {group}</span>\nby {CHARACTERS[starter][0]}\n"
                   f"with {replies} repl{'y' if replies == 1 else 'ies'}.\n"
                   f"<div>Last reply: 19:30, Mon 15 Jun 2026 by <span>{CHARACTERS[starter][0]}</span></div></div>")
    flag = "<div class='threadflag closed notice'></div>" if closed else "<div class='threadflag'></div>"
    return (f"<li class='{cls}'><div class='threadstate'></div><div class='threadinfo'><div class='threadtitle'>"
            f"<a href=\"{href.replace('&', '&amp;')}\">{mark}{title}</a></div>"
            f"<ul class='threadlinks'><li>{last}</li></ul></div>{flag}<div class='threaddetails'>{details}</div></li>")


def support_page(body):
    return f"<!doctype html><html><head><title>RPoL: {GAME}</title></head><body>{LOGOUT}<section>{body}</section></body></html>"


def cast_row(ci):
    name, role, _, _ = CHARACTERS[ci]
    who = (f'<a href="/gameinfo.php?action=viewdescription&gi={GI}&ci={ci}" title="View the character description for {name}">{name}</a>')
    return (f"<div class='hovershow'><div class='info_box'><div class='table w-100'><div class='tr vat'>"
            f"<div class='td p0 w-45'>{who}<div class='hidden med'>Posts: 5</div></div><div class='td'>5</div>"
            f"<div class='td'>{role}</div><div class='td'>01 Jun '26</div></div></div>"
            f"<div class='hidden med'>View: <a href=\"/gameinfo.php?gi={GI}&amp;action=viewdescription&amp;ci={ci}\">Description</a>"
            f"</div></div></div>")


def build_pages() -> dict:
    """{path?query: html} for every page the scraper may request."""
    pg = {}
    pg["/"] = (f"<html><head><title>RolePlay onLine! Welcome</title></head><body>{LOGOUT}"
               f"<h1>Your games</h1><p><a href=\"/game.php?gi={GI}&amp;date=1\" title='Last posted message: 19:30 Last read message: 19:30'>"
               f"{GAME}</a></p></body></html>")
    pg[f"/game.php?gi={GI}&filter="] = f"<html>{LOGOUT} filter form</html>"
    rows = "".join(list_row(i, ti, title, grp, st, len(msgs) - 1, closed, notice)
                   for i, (ti, title, grp, st, closed, notice, msgs) in enumerate(PUBLIC))
    pg[f"/game.php?gi={GI}"] = (f"<!doctype html><html><head><title>RPoL: {GAME}</title></head><body>{LOGOUT}"
                                "<section class='gamemenu'><div id='threadfilter'> (Groups 0, O, P) "
                                f"[<a href=\"?gi={GI}&amp;filter=\">Filter</a>]</div><ul><li class='heading'>Thread Title</li>{rows}</ul></section></body></html>")
    prows = "".join(list_row(i, ti, title, "", msgs[0][0], len(msgs) - 1, priv=True, to=to, date=f"9{ti}")
                    for i, (ti, title, msgs, to) in enumerate(PRIVATE))
    pg[f"/private.cgi?gi={GI}"] = f"<html>{LOGOUT}<section class='gamemenu'><ul>{prows}</ul></section></html>"
    for ti, title, grp, st, closed, notice, msgs in PUBLIC:
        rendered = []
        for n, (ci, subj, body, src) in enumerate(msgs, 1):
            own = ci == ME
            rendered.append(message(n, ti, ci, subj, body, 5 + n, own=own, closed=closed))
            if src is None and not closed:  # an open thread always has an edit or quote form
                src = re.sub(r"<br\s*/?>", "\n", body)
            if src is not None:
                if own:
                    pg[f"/message.cgi?gi={GI}&ti={ti}&mi={n}&priv=&pos=0"] = form("\n" + src, subject=subj)
                elif not closed:
                    pg[f"/message.cgi?gi={GI}&ti={ti}&q={n}&pos=0"] = form(f"<quote {CHARACTERS[ci][0]}>{src}</quote>")
        pg[f"/display.cgi?gi={GI}&ti={ti}&date=111&msgpage=&show=all"] = thread_page(ti, title, grp, st, rendered, closed=closed)
    for ti, title, msgs, to in PRIVATE:
        rendered = []
        for n, (ci, body, src) in enumerate(msgs, 1):
            own = ci == ME
            rendered.append(message(n, ti, ci, "Re: " + title if n > 1 else title, body, 5 + n, priv=True, own=own))
            if src is None:
                src = re.sub(r"<br\s*/?>", "\n", body)
            if src is not None:
                mi = n - 1
                if own:
                    pg[f"/message.cgi?gi={GI}&ti={ti}&mi={mi}&priv=1&pos=0"] = form("\n" + src, subject=title)
                else:
                    pg[f"/message.cgi?gi={GI}&ti={ti}&q={mi}&priv=1&pos=0"] = form(f"<quote {CHARACTERS[ci][0]}>{src}</quote>")
        pg[f"/display.cgi?gi={GI}&priv=1&ti={ti}&ci={ME}&date=9{ti}&msgpage=&show=all"] = thread_page(
            ti, title, "", msgs[0][0], rendered, priv=True)
    pg[f"/gameinfo.php?gi={GI}"] = support_page(
        "<h2>About this game</h2><p>The Lantern Road is an invented game used to demonstrate the archiver. "
        "A small group follows an old road from the town of Harrow to the river ferry, carrying lanterns.</p>"
        f'<img src="/img/map.png"><a href="/gameinfo.php?action=viewmap&amp;gi={GI}">Game Map</a>'
        f'<a href="/gameinfo.php?action=cast&amp;gi={GI}">Cast</a>')
    pg[f"/gameinfo.php?action=cast&gi={GI}"] = support_page("".join(cast_row(ci) for ci in CHARACTERS))
    pg[f"/usermodules/profile.cgi?gi={GI}"] = support_page(
        f'<h3>Your character</h3><p>Mira Vale</p><a href="/usermodules/profile.cgi?action=rolls&amp;gi={GI}&amp;ci={ME}&amp;timestamp=555">rolls</a>')
    pg[f"/usermodules/profile.cgi?action=rolls&gi={GI}&ci={ME}&timestamp=555"] = support_page(
        "<h3>Mira Vale's rolls</h3><p>No rolls yet.</p>")
    pg[f"/usermodules/profile.cgi?action=spad&gi={GI}"] = support_page(
        "<h3>ScratchPad</h3><pre>Remember: the lantern answers only to me.</pre><p>Last saved Mon 15 Jun.</p>")
    pg[f"/usermodules/diceroller.cgi?gi={GI}"] = support_page(
        "<div class='info_box'><form>Roll dice here</form><a href='/usermodules/diceroller.cgi?gi=%s'>Refresh the dice log</a></div>"
        "<div class='info_box'><p>10:02 Mon 15 Jun: <span class='b'>Mira Vale</span> rolled 1d20: 14</p>"
        "<p>10:05 Mon 15 Jun: <span class='b'>Tobin Reed</span> rolled 2d6: 7</p></div>"
        "<div class='info_box'><a href='/usermodules/diceroller.cgi?gi=%s'>Refresh the dice log</a></div>" % (GI, GI))
    pg[f"/gameinfo.php?action=viewmap&gi={GI}"] = support_page(
        '<img src="/img/map.png">There is one map of the road.')
    for ci, (name, role, tag, _) in CHARACTERS.items():
        pg[f"/gameinfo.php?action=viewdescription&gi={GI}&ci={ci}"] = support_page(
            f"<div class='info_table'><h2>{name}</h2><img src='/img/portrait-{ci}.png'><p>{tag}. "
            f"{name} is a {role.lower() if role != 'GM' else 'game master'} in The Lantern Road.</p></div>")
        pg[f"/gameinfo.php?gi={GI}&ci={ci}"] = support_page(f"<h2>{name}</h2><p>{role}</p>")
    return {k: v for k, v in pg.items() if v is not None}


def binaries() -> dict:
    out = {f"/img/portrait-{ci}.png": ("image/png", png(c[3])) for ci, c in CHARACTERS.items()}
    out["/img/map.png"] = ("image/png", png((120, 160, 110), 96))
    out["/img/river.png"] = ("image/png", png((90, 120, 150), 96))
    return out


LOGIN_PAGE = (b"<html><head><title>RolePlay onLine! (demo site)</title></head><body style='font-family:sans-serif;margin:3em'>"
              b"<h1>The demo site</h1><p>This is a stand-in for the real RPoL login page, used only to show "
              b"<code>rpol-scrape login</code>. Nothing here is real.</p>"
              b"<p><a href='/demo-login' style='font-size:1.3em'>Log in as the demo player</a></p></body></html>")


def make_server(port=0):
    pages, bins = build_pages(), binaries()
    requests = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, status, body, ctype="text/html", extra=()):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for k, v in extra:
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            cookie = self.headers.get("Cookie", "")
            requests.append(self.path)
            if self.path in bins:
                ctype, body = bins[self.path]
                return self._send(200, body, ctype)
            if self.path == "/demo-login":
                return self._send(302, b"", extra=[("Location", "/"), ("Set-Cookie", "uid=demo; Path=/"),
                                                  ("Set-Cookie", "read=demo; Path=/")])
            page = pages.get(self.path)
            if page is None:
                return self._send(404, b"not found")
            if "uid=demo" not in cookie:
                return self._send(200, LOGIN_PAGE)
            return self._send(200, page.encode())

    server = ThreadingHTTPServer(("127.0.0.1", port), H)
    server.requests = requests
    return server


if __name__ == "__main__":
    s = make_server(int(sys.argv[1]) if len(sys.argv) > 1 else 8765)
    print(f"demo site on http://127.0.0.1:{s.server_port}  (Ctrl-C to stop)", flush=True)
    try:
        s.serve_forever()
    except KeyboardInterrupt:
        pass
