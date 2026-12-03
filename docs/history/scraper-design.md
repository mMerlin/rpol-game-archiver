# RPoL scraper: planned features, findings and decisions

Updated Nov 21, 2026. Companion to `rpol-site-structure.md`. Status: stage 1 (collect) is built and was run on one game (milestones M1 to M7 in `scraper-implementation-plan.md`); stages 2 and 3 are not started.

## 1. Goals

- Archive **all public and private threads** of a chosen game, plus the supporting pages (cast, character descriptions, game information, dice log, and so on).
- Beyond archiving, allow access to posts in several orders:
  - by message sequence within a thread;
  - by date for one character, globally or within one thread.
- Do content filtering **afterwards**, as a separate step. The scrape itself takes everything the account can see.
- Multiple games may be scraped at different times, so nothing about one game is hard-coded.

## 2. Process design

Three separate stages. Each can be run on its own and re-run safely.

| Stage | Command (working name) | Job |
|---|---|---|
| 1. Collect | `rpol-scrape` (`run`, `sources`, `update`, `report`, ...) | Fetch pages and save the **raw HTML** unchanged, with a manifest (URL, time, status, hash) so runs can resume and skip finished pages. |
| 2. Build | `build` | Parse the saved HTML into records and write them into a TiddlyWiki. Re-runnable without touching the site, so parser fixes never need new requests. |
| 3. Filter / categorize | separate step | Tag or exclude tiddlers (private or personal threads, categories). Can be done by the user or by an AI session. |

- The scraper is a **standalone process**. A user or an AI session can start it.
- It **asks which game** to process, from an argument, an environment variable (`RPOL_GAME`), a config file, or a choice from the game list on the home page (links of the form `game.php?gi=…`).
- On first use for a game it collects the keys and tags it needs (game id, viewer character id `ci`, user id, thread ids and their `date` values, which must come from the page links).
- Starting page is the site home page of the logged-in user. The user name shown there can differ between archive runs, so **no user or character name is hard-coded** in any check.
- Follow every list page with next-page links (`threadpage=`, `msgpage=`) to capture full content.
- For threads, `show=all` (the "[all]" link) gives the whole thread on one page. **Decision (STOP 3): use `show=all` by default; page by page is the fallback** for threads over about 1000 messages, where RPoL documents that `show=all` stops working. Because paging shifts every boundary when a message is added, update runs must refetch all pages of a changed paged thread. Built (M3): a `show=all` response is set aside as `all-unusable.html` and the thread fetched page by page when it carries the site's "disabled" notice, has no messages or whole-thread marker, or stops short of the list's count; verified on a 1,020-reply thread of another game. Updates (M7) compare each saved page with the list's reply count and last reply and refetch only what is behind; see `rpol-scrape update`.

## 3. Access and session

Findings (read through the Claude in Chrome extension and tested with a Python script):

- Plain GET requests return fully rendered pages. No JavaScript or browser is needed to fetch content.
- Cookies on `rpol.net`: `uid` (session-only, 70 characters), `session` (session-only), `read` (session-only, about 300 characters), `persistent`, `tc`, `tz`. None are HttpOnly, none are Secure, all SameSite=Lax.
- **`uid` is enough to get pages, but the scraper should also send the `read` cookie.** `uid` alone gets the home page, the game page and the private thread list. Without `read`, the server cannot tell what has been read, and after the probe tests the 3 newest private threads showed as having new content in the user's own browser session (Nov 11, 2026). Send `read` (and let the server update it) so fetched threads are not marked unread. The earlier plan to withhold it was wrong. Treat the cookie file as holding `uid` and `read`; the other cookies are set by the server on first contact.
- **The server keeps the session after the browser exits.** The old `uid` still worked after the user left the site in the browser (no explicit logout) and again a few hours later (17:11 CST, 9 Nov 2026). Longer lifetime is untested; recheck the next day.
- Logged-in pages contain the link `/login.cgi?specialaction=logout`. Logged-out pages show "Log In". Response size also differs (about 14 KB logged out, 19 to 38 KB logged in). The logout link is the generic **logged-in marker**.

Decisions:

- The baseline auth method is a **pasted cookie**. The user copies `document.cookie` from a logged-in rpol.net tab into `~/.config/rpol-scrape/cookie.txt` (directory mode 700, file mode 600). The scraper reads the `uid` and `read` values from it and sends both. Cookie values must never be printed, logged or pasted into chat.
- Reading the browser's cookie database is **dropped**: three of the cookies are session-only and may never reach disk, and Chrome encrypts the rest.
- **For development, use a dedicated Chrome profile with a remote debugging port (CDP).** The user logs in by hand and leaves that browser running. A script or an AI session can attach to watch what is happening for debugging. Chrome 136 and later refuses a debug port on the default profile, so a separate `--user-data-dir` is required. **Set up Nov 11, 2026** (Chrome is the Flatpak `com.google.Chrome`):
  `flatpak run com.google.Chrome --user-data-dir=$HOME/.var/app/com.google.Chrome/rpol-cdp-profile --remote-debugging-port=9222 --remote-debugging-address=127.0.0.1 https://rpol.net`
  The profile directory is mode 700, and the port listens on localhost only. Check it with `curl http://127.0.0.1:9222/json/version`. The user logs in by hand in that window; the profile starts with no login.
- **`rpol-scrape login` (built Nov 20, 2026)** replaces the Playwright idea: it launches Chrome with a separate profile and a loopback debug port (the CDP approach above, using `websocket-client`), reads `uid` and `read` through `Storage.getCookies`, verifies them with one GET, and writes the 600-mode cookie file plus `user-agent.txt`. `uid` and `read` are session cookies, so a restarted browser needs a new login. Playwright is not needed.
- Scripted username and password login is a last resort only.

Safeguards the scraper must have:

- **Login check:** abort when a response lacks the logged-in marker. Never archive a login page as content. Report clearly so the user can paste a fresh cookie.
- **GET-only URL allowlist** built from the URL map in `rpol-site-structure.md`. The rule is: **never submit a form or follow the target of a submit button**; the scraper issues GET requests only. Edit and quote links are fine, because they are plain GETs that open a form (see 5a) and the scraper never POSTs it. **Never request** these:
  - `login.cgi` (logout, relog): the logout link is a plain GET and would end the session;
  - Delete Thread and delete-post links, and anything else that changes state with a GET;
  - any `message.cgi` request that carries a submitted form (POST).
  The allowlist, not a broad ban on edit links, is what keeps this safe. Check each new link pattern before adding it.
- **Pacing:** throttle requests (the probe uses 2 seconds between requests). Stop on HTTP 429 or 5xx, retry with back-off, and keep the same User-Agent as the browser that logged in.
- HTTPS only.

## 4. Pages to capture

From `rpol-site-structure.md`. Raw HTML for all of them in stage 1.

- Thread lists: `game.php?gi=` with `threadpage=N` (public), `private.cgi?gi=` (private, one page).
- Threads: `display.cgi?gi=&ti=&date=` with `msgpage=` and `show=all`; private threads also need `priv=1` and `ci=`.
- Supporting: cast, game information, character descriptions (by `ci`), the user's character details, dice roller and log, per-character rolls, map and scratchpad (unopened so far).
- Known gaps: the built-in private "Download" link fails for this account. Some threads named in character history may be missing or removed. The dice log only goes back to 12 Sept 2021. The cause is unknown; a cap on stored bytes or on the number of stored rolls seems more likely than a date cutoff (user's view, untested).

## 5. Archive format: TiddlyWiki (feasible, tested)

Tested by adding sample post tiddlers to a copy of `wiki/TiddlyWiki-rubb.html` (TiddlyWiki 5.3.8 with the RUBB plugin 0.0.29) and rendering with the Node CLI.

- The wiki is one HTML file. Tiddlers are a JSON array in `<script class="tiddlywiki-tiddler-store">`. The build step can append to it, or write JSON that the `tiddlywiki` CLI loads. The RUBB parser must exist at **boot** (inside the base file or a `plugins/` directory), not be loaded afterwards.
- **Post tiddler:** `type: text/x-rubb`, body as `text`, tagged `post`, with fields `game`, `thread`, `msg`, `author`, `ci`, `posted` and `subject`. Titles such as `<gi>/<ti>/<msg>` (public) and `<gi>/priv/<ti>/<msg>` (private), since private message numbers restart per thread.
- **Indexes are filters, not stored lists** (as built, B5; see `build-implementation-plan.md`):
  - thread order: `[tag[post]field:in-thread[<gi>/<ti>]nsort[pos]]`
  - one character by date: `[tag[post]field:character[<gi>/char/<ci>]sort[when]]`
  - one character within a thread: add `field:in-thread[<gi>/<ti>]` (private threads are `<gi>/priv/<ti>`).
- **Sequenced view (revised Nov 11, 2026, from manual tests).** Split each post into a *meta* tiddler (the left column: author, role, post count, tagline, time) and a *body* tiddler. Transclude them by title with the `rubb:` type prefix, which makes the plugin parse the body:
  `<details><summary>[[Subject|rubb:test:post body]]</summary>{{rubb:test:post meta}}</details>{{rubb:test:post body}}`
  This approximates an rpol thread view: the left column sits in the collapsed details and the body shows below it.
  - Tiddler types: meta is `text/plain` (`text/x-rubb` also works); the tiddler holding the `<details>` markup is `text/vnd.tiddlywiki` or a blank type (same effect); the body tiddler is `text/x-rubb`.
  - **Condensed variant:** a wrapper with `<details><summary>msg #3</summary>{{rubb:test:post body2}}</details>`, where `body2` has the default type and holds the structure above. This gives a one-line-per-post start view.
  - Do **not** use `{{!!text}}` for bodies without the `rubb:` form: it treats the body as wikitext and skips the RUBB parser.
  - Open: where to put link markers that jump to the meta or body tiddlers. Low priority, since the goal is archiving; such access is only needed to set filtering flags.
  - The earlier `<$transclude tiddler=<<currentTiddler>> mode="block"/>` approach did not match manual tests; replace it when the build step is written.
- Verified rendering: quotes, spoilers, `[Private to …]` lines, colours. `[roll=…]` shows a 🎲 placeholder because results are not available offline.
- Non-post pages (cast, game info, dice log): built as inline wikitext holding the site's HTML (a `text/html` tiddler is shown in a fixed-size iframe), plus parsed fields on the character tiddlers. RUBB does not apply.
- Planned fields: `posted-raw` for the site's own time string, and the original post HTML kept in the raw files (or a `raw-html` sidecar field).
- **Source of the post body: original RUBB, not converted HTML.** See section 5a. The thread parser (`thread.py`) keeps each post's body as raw HTML plus the post's links (quote, reply and, on own posts, edit), so the sources stage can plan from the saved pages.

## 5a. Getting the original RUBB (tested Nov 9, 2026)

The post pages carry two GET links per message. Each opens a form whose textarea holds the post's RUBB source. The forms POST to `message.cgi`, so the scraper only GETs them and never submits.

| Source | Link pattern | Works for | Result |
|---|---|---|---|
| Edit | `message.cgi?gi=&ti=&mi=<msg>&priv=<1 or empty>&pos=` | **Own posts only**, including in closed threads (tested on a closed public thread and on a private thread) | The post's exact source, with no wrapper. |
| Quote | `message.cgi?gi=&ti=&q=<msg>&pos=` (public, short form) or `…&priv=1&reply=yes&subject=&ci=&pos=` (private) | **Other authors' posts**, only while the thread is open | The source wrapped in `<quote Author>…</quote>`. An **open public thread** (other authors' messages) and a private thread returned the text. A closed public thread returned "Sorry, this thread is closed." with no text. |

- Textarea id is `messagetext`; its content is HTML-escaped and needs unescaping. Strip the `<quote Author>…</quote>` wrapper from quote results, then any leading blank lines and trailing white space (checked against the rendered posts at STOP 7, including posts with RUBB formatting). The author comes from the rendered post, not from the wrapper. Own posts in a closed thread are still reachable through the edit link (confirmed in the browser and by the stage); other authors' posts in a closed thread have no source, and the full run counted these, and a few posts without either link or with an ambiguous repeated number.
- Built as `rpol-scrape sources` (M6): one GET per post, written append-only to `sources.jsonl` per thread with `post_author`, `via` (edit, quote or none) and `status`. No POST is ever sent, and only `message.cgi` links with the parameters gi, ti, mi, q, priv, pos, reply, subject and ci are requested, so delete links are refused. A full game took one request per post that has a form.
- Neither source gives the author's other posts in closed public threads. For those, only the rendered HTML is available, so the build step still needs an HTML-to-RUBB conversion as a fallback. Quote on open public threads is confirmed (Nov 9, 2026), and the public quote link needs only `gi`, `ti`, `q` and `pos`. It is not yet known how many threads are open or closed; the thread page shows a "Thread closed" flag (absent on open threads), and the thread list does not.
- One extra request per post: a full game is thousands of requests, so pacing matters and the fetched sources need caching in the raw store.
- The quote form lists every thread participant as `privateto <ci>` inputs, which exposes the recipient list for private threads.
- The edit page may include fields the rendered page lacks, such as the `subject`.

## 5b. Dice rolls

- **May not occur in older games.** Inline `[roll=…]` tokens were probably added to rPol and RUBB later, and may never have been used in some games. Dice-log entries do not imply tokens in posts: many players type the result as plain text, as was done before the token existed. None appeared in the pages fetched so far in the probed game. The scraper should still handle them, and the build step should report how many it found.
- Source form: `[roll=<epoch>.<n>.<ci>]`. The token carries no result. `<epoch>` is a Unix time in UTC (1788487812 is 2026-09-04 02:10:12 UTC).
- Rendered form (from a manual probe of another game, user-supplied):
  `<span style="border-bottom: 1px dotted #e95000;" data-tip="20:10, Thu 03 Sept: Example Character rolled 10 using 2d6+2 with rolls of 6,2.&nbsp; Example memo" class="helphover">10</span>`
  The span text is the total; the hover text is in `data-tip`.
- **Plan:** in the build step, read `data-tip` from the rendered span and append it after the id, giving
  `[roll=1788487812.42946.12345:20:10, Thu 03 Sept: Example Character rolled 10 using 2d6+2 with rolls of 6,2.&nbsp; Example memo]`.
- **The plugin already supports this form** (wrapper.js in the reference file, version 0.0.29). Its token pattern is `[roll=<id>` then an optional `:` and everything up to the first `]`. So the first `:` after the id starts the details, any further `:` stays in the details, and a `]` inside the details would end the token early. **The build step must therefore escape `]` in the details**, for example as `&#93;`. The plugin decodes entities such as `&#93;` and `&nbsp;` itself.
- How the plugin shows it: a 🎲 marker with the details as hover text (`data-tip`), and the same text with `&nbsp;` decoded. A bare token with no details shows an inert 🎲 with "result not available offline". The hover text is plain text: RUBB tags inside it are not interpreted and show literally on hover (confirmed by the user and by the 0.0.29 code). The marker does not show the total, only the hover text does.
- **Time zone:** the `data-tip` time is in the viewer's zone (here GMT-6) and has no year. The epoch in the id is exact UTC, so the build step can compute a full UTC time from it. Requests that send only `uid` should give GMT+0 text; the details should be stored as the page returned them.
- **Correction (Nov 21, 2026, from the saved pages):** the rendered span's text *is* the token, `<span style='border-bottom: 1px dotted #e95000;' data-tip='…' class='helphover'>[roll=<epoch>.<n>.<ci>]</span>`, so the id is in the rendered HTML and a roll in a converted post needs no matching by order. For rolls whose data has expired the `data-tip` is "Missing, cannot find the roll." (all 10 in the probed game's posts). The older text below assumed the id was absent.
- Matching a rendered span to its source token (older note, see the correction above): two candidates exist:
  - **Order of spans** within a post (earlier plan).
  - **The `data-tip` attribute**, whose text has the fixed shape `<time>: <Character> rolled N using ... with rolls of ...`. A span whose `data-tip` matches that shape is a roll, and its `ci`-bearing source token can be paired by order among rolls only.
  - **`helphover` and `data-tip` are not unique to rolls.** The RUBB plugin's styles say `.helptip`/`.helphover` is rpol's generic site-wide hover-tooltip mechanism, and the plugin reuses the same primitive for spoiler and hidden text. Rolls are not the only users, so select by the `rolled ... using` shape in `data-tip`, not by class alone. Not yet checked on the live site; inspect a spoiler and a roll in the raw HTML to confirm.
- Next step: find any post in any game the user can view that contains a roll, to confirm the markup and the one-to-one span order.

## 6. Implementation choices

- Language: **Python** (recommended). `requests`, `httpx`, `lxml` and `beautifulsoup4` are already installed. Playwright would be optional, for login only.
- Raw storage: `data/raw/<game>/…` plus a manifest; fetched RUBB sources as one append-only `.jsonl` per thread (see `data/README.md`). Parsed output and wiki built from it.
- Everything configurable per run: game id, cookie file path, output directory, request delay.

## 6a. Reference TiddlyWiki file

`wiki/TiddlyWiki-rubb.html` (TiddlyWiki 5.3.8, RUBB plugin `$:/plugins/philduby/rubb` 0.0.29) will become a **version-controlled project file**. It and the plugin inside it can be edited like any source file; the earlier assumption that it is a fixed third-party reference is dropped. Rechecked Nov 11, 2026: the store holds 9 tiddlers (core, the plugin, two themes), and the plugin's `wrapper.js` and `styles` contain no network, cookie or eval code. The flags noted earlier looked like a side effect of how the file was produced, which the user has since corrected by hand.

## 7. Work done so far

**Stage 2 (Nov 29, 2026):** the `rpol-build` package (milestones B1 to B5 in `build-implementation-plan.md`) turns the saved files into one TiddlyWiki per game, with no requests: records, HTML to RUBB conversion with a render check, characters, supporting pages, embedded images, thread selection and exclusion, views and saved filters, and a build report.

**Stage 1 (Nov 21, 2026):** the `rpol-scrape` package in `python/` (140+ tests, all against a local fake site) collects thread lists, every public and private thread, supporting pages (cast, characters, map, rolls, game information, scratchpad), images and RUBB sources, with a resumable raw store, `update` for later runs and `report` for coverage and gaps. Run on a real game of about seventy threads and thousands of posts. The rest of this section describes the early setup.

Project layout created Nov 11, 2026 (see the README of that time): `python/` package with `cookies.py` and `safety.py` (14 pytest tests passing), `node/` with a `node:test` check of the base wiki, `tools/` for probes (removed before publication), `data/` unversioned. No git repository yet.

- `tools/cookie_probe.py` (removed before publication; its finding, that `uid` and `read` are the only cookies needed, is recorded above): sent read-only GETs for the home, game and private-list pages with different cookie subsets and printed pass or fail.
- `~/.config/rpol-scrape/cookie.txt`: the user's cookie, created by the user.
- A scratch TiddlyWiki test setup (Node CLI 5.3.8) in the session scratchpad. Not part of the project.

## 8. Open questions

- [ ] How long does the `uid` session last (overnight, days)?
- [x] `show=all` against paging: `show=all` is used first; it is disabled by the site over about 1,000 messages, then the thread is paged (decided at STOP 3).
- [x] Private thread count: the list has one page; the earlier "45" was a wrong note (see `private/` game notes). The browser and `rpol-scrape inventory` agree.
- [ ] Which private threads to include. Decision deferred to the filter step; the scrape takes all.
- [ ] How to find the viewer's `ci` and user id automatically (probably from the home and game pages). The home page lists the user's games as `game.php?gi=N` links whose text is the game name; `rpol-scrape games` parses them, and `--game` accepts a name.
- [ ] Capture link targets behind "link to a message in this game".
- [x] Open the unvisited pages: game information, map, scratchpad, cast and character descriptions are saved by `run --supporting` (M5). Still open: the dice log's own paging, and maps other than the main one (GET `&gamemap=<n>` unverified).
- [x] Request pacing: 2 s between requests held for the full run including one request per post for sources; the mean response time was about 1.2 s and no run stopped on HTTP 429. A 429 that was retried successfully is not recorded. The site's real tolerance is not known, so 2 s stays.
- [ ] Check whether the probed game has any inline rolls at all; confirm span order matches token order on a real example.
- [x] Open or closed is visible in the thread list (class `closed` on the row flag), so the sources stage can plan from the inventory without fetching threads. `rpol-scrape inventory` shows it.
- [ ] Why does the dice log stop at 12 Sept 2021 (size or count cap)?
- [ ] Confirm that sending only `uid` always gives GMT+0.
- [x] Set up the CDP development browser (running; login by hand still pending). Attached over CDP (`websocket-client`, `Storage.getCookies`) on Nov 11: the logged-in profile holds `uid` (70, session), `read` (298, session), `session`, `persistent`, `tc`, `tz`, plus **`cf_clearance`** (295, persistent, HttpOnly), a Cloudflare clearance cookie not seen in the user's browser list before. A plain-request scraper may need it (and the browser's User-Agent) if Cloudflare challenges it; **tested Nov 11: not needed.** Every subset from `uid` alone to all cookies, with or without `cf_clearance`, passed on home, game and private list (HTTP 200, same sizes) using the browser's User-Agent. One difference: the private list is 38381 bytes with `uid` only and 37639 with `read` added, so `read` changes the page (read markers), which supports sending it. Cloudflare may still challenge heavier traffic. Reading it needs CDP, since `document.cookie` hides HttpOnly cookies.
- [ ] Choose whether stage 2 writes straight into the HTML store or builds through the Node CLI.
