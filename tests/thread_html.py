"""Builds thread pages in the structure of the real site (verified for the whole-thread view).

The page bar and the closed marker of paged views are ASSUMED until a real paged page is saved.
"""
LOGOUT = "<a href='/login.cgi?specialaction=logout'>Logout</a>"


def message(n, author="Pat", ci=12, role="player", posts=100, body="Hello.", edited=False,
            ti=9, priv=False, subject="Re: Topic", own=False):
    extra = ""
    if own:
        extra = (f"<li><a href='/message.cgi?gi=1&amp;ti={ti}&amp;mi={n}&amp;priv=&amp;pos=0'>edit</a></li>"
                 f"<li><a href='/message.cgi?action=delete&amp;gi=1&amp;ti={ti}&amp;mi={n}&amp;priv='>delete</a></li>")
    sysmsg = ("<span class='systemmessage' title='Message information.'>"
              "This message was last edited by the player at 16:12, Wed 24 June.</span>") if edited else ""
    return f"""		<div class='message'>
			<a id='{n}'></a>
			<div class='messagedetails'>
				<span class='messageauthor'><a href="/gameinfo.php?action=viewdescription&gi=1&ci={ci}">{author}</a></span>
				<a class='characterportrait' href="/gameinfo.php?action=viewdescription&gi=1&ci={ci}"><img class='portrait-thumb'></a>
				<div class='authoringdetails'>
					<div class='characterdetails'>{role}, {posts:,} posts</div>
					<div class='charbiolines'>
						<div class='characterbio bio1'>Tagline one</div>
						<div class='characterbio bio2'>Tagline two</div>
					</div>
					Wed 24 Jun 2026<br>at 0{n % 10}:20
				</div>
				<div><ul class='horizontal-list'>
					<li><a href='/message.cgi?gi=1&priv=1&privateto+{ci}=id'>PM</a></li>
					<li><a href='/gameinfo.php?gi=1&ci={ci}'>Info</a></li>
				</ul></div>
			</div>
			<div class='messagecontent'>
				<div class='messagetitle'>
					<ul class='messageheader horizontal-list right'>
						<li><a href='/message.cgi?gi=1&ti={ti}&q={n}&pos=0'>quote</a></li>{extra}
						<li>msg #{n}</li>
					</ul>
					<h2 class='dib'>{subject}</h2>
				</div>
				<div class='cb'></div>
				<div class='messagebody' id='msg{n}'>
 {body}<br>
 <br>
 {sysmsg}
				</div>
			</div>
		</div>
"""


def page(ti=9, title="Topic", messages=(), mode="all", cur=1, total=1, date=222, priv=False, ci=77,
         other_links="", reverse=False):
    q = f"gi=1&amp;ti={ti}" + (f"&amp;priv=1&amp;ci={ci}" if priv else "")
    if mode == "all":
        nav = "<li>(showing entire thread)</li><li>[<a href='#bottom'>bottom</a>]</li>"
    else:
        links = "".join(f"<li><a href='/display.cgi?{q}&amp;msgpage={p}&amp;date={date}'>{p}</a></li>"
                        for p in sorted(range(1, total + 1), reverse=reverse) if p != cur)
        allink = f"<li>[<a href='/display.cgi?{q}&amp;date={date}&amp;msgpage=&amp;show=all'>all</a>]</li>"
        nav = f"<li>Page: {cur} of {total}</li>{links}{allink}{other_links}"
    return f"""<!doctype html><html><body>{LOGOUT}
	<section class=''>
<a id='top'></a>
	<div class='threadheader'>
	<h1>{title}</h1><div class='threaddetails'>
		<span>Posted by Gm</span><span>For group P</span></div></div>
		<div class='topthreadnav'><ul>{nav}</ul></div>
{''.join(messages)}
		<div class='bottomthreadnav'><ul>{nav}</ul></div><a id='bottom'></a>
	</section></body></html>
"""


def thread(n, ti=9, title="Topic", **kw):
    return [message(i, ti=ti, ci=10 + i % 3, author=f"Pat{i % 3}", **kw) for i in range(1, n + 1)]
