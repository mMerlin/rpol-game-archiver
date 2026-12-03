# Scraper implementation plan (stage 1: collect)

Plan for building the `rpol_scrape` collect stage in `python/`. Builds on `scraper-design.md` (decisions) and `rpol-site-structure.md` (pages). Parsing to JSON Lines and the wiki build are later plans.

## 1. Principles

- **Resumable from the first milestone.** Every milestone can be killed at any moment and re-run without repeating finished work or corrupting the store.
- **Stop points are real stops.** Each milestone ends with a manual check; the next milestone does not start until the user signs off. Real requests are limited by flags during development.
- **Minimal state.** The manifest is the only persistent state. The to-do list is *derived* each run by reading saved raw files, so there is no queue file to get out of sync.
- **Small request budgets while developing.** Every run command takes `--max-requests`; defaults are low until milestone M3.
- **GET only, allowlisted, paced.** Every request goes through one function that enforces the allowlist (`safety.is_allowed`), the logged-in check, pacing and back-off. No other code touches the network.

## 2. Continue and restart design (built in M0)

**Raw store** (`data/raw/<gi>-<game-slug>/`, layout in `data/README.md`):

- One HTML file per fetched page, at a path built from ids plus readable slugs (section 2a). Written to a temp file, then renamed, so a half-written file never exists.
- `manifest.jsonl`: append-only, one line per fetch attempt: `url` (as fetched, including `date`), `key` (canonical key, see below), `kind`, ids (`ti`, `ci`, `page`), `title` (exact, unescaped), `file`, `status`, `bytes`, `sha256`, `fetched`, `parent` (the page whose link produced it), `note`. The **last line for a key wins**. A truncated final line is discarded on read. Response headers are never stored (no `Set-Cookie` values on disk).
- Files are found through the manifest by `(kind, id, page)`. Code never parses a filename to learn what a file is.

### 2a. Naming and identity

- **Identity is the ids**; names are labels. The canonical key is built from `kind`, `gi`, `ti`, `ci`, `priv`, page number and `show=all`. The `date` parameter is **left out of the key** (it looks session-specific). Links are still fetched exactly as given, since the server may need `date` for paging. Verify at STOP 1 by fetching one thread page twice with different `date` values and comparing bodies.
- **Slug function** (one tested function in `store.py`): NFKD normalise and drop combining marks, lowercase, runs of characters outside `[a-z0-9]` become a single `-`, trim `-`, cap at about 40 characters at a word boundary, empty result is omitted. The id is always in the name, so collisions and case-insensitive filesystems are harmless.
- **Slug is chosen once**, at first save, and reused on every refetch even if the title changes. Existing folders are found by glob (`<ti>-*`, `<ci>-*`, `<gi>-*`). Only an explicit `rename` command changes a slug.
- **Folder per thread and per character:**

```text
data/raw/<gi>-<game-slug>/
  game.json                       exact game name, gi, viewer ci (no cookies)
  manifest.jsonl
  lists/public-p<nnn>.html        lists/private-p<nnn>.html   (pages found from links, never constructed)
  threads/public/<ti>-<title>/p<nnn>.html ... all.html, sources.jsonl
  threads/private/<ti>-<title>/p<nnn>.html ... all.html, sources.jsonl
  characters/<ci>-<name>/description.html, info.html, sheet.html (own character only), rolls.html
  pages/cast.html gameinfo.html dicelog.html map-<m>.html scratchpad.html
  images/<sha8>.<ext>
data/raw/_account/home-<timestamp>.html     outside any game folder
```

- **Game folder:** created as `<gi>-<slug>` once the name is known (from the home page selection, or from the game page, held in memory until then).
- **Home page:** account data, not game content. It is saved under `_account/` and used only to discover the game list and the user name. The raw store as a whole is still private, since most pages greet the user and list recipients; sharing safety comes from the filter stage.
- **Refetch:** if the content hash differs, the old file is kept as `<name>@<fetch-time>.html` and the new one takes the plain name.
- Pages of unknown kind are stored as `pages/other-<hash8>.html`.

**Frontier (what is still to do):** computed at the start of each run:

1. Seed URLs for the chosen game.
2. For each manifest entry with status 200, parse the saved file and emit the links it implies (next list page, thread pages, and so on).
3. Frontier = emitted URLs without a successful manifest entry.

Because discovery reads saved files, killing the process loses at most the request in flight.

**Commands and controls:**

| Control | Meaning |
| --- | --- |
| `rpol-scrape run --game N` | Continue: do all remaining work |
| `--max-requests N` | Stop cleanly after N network requests |
| `--kinds a,b` | Only fetch these page kinds (for example `thread-list,private-list`) |
| `--stop-after KIND` | Finish the current stage of work, then stop |
| `--dry-run` | Print the frontier (counts by kind, first few URLs); no requests |
| `rpol-scrape status` | Counts per kind: done, pending, failed; last fetch time; bytes stored |
| `data/STOP` file | If present between requests, stop cleanly (lets you halt a background run) |
| `--refetch KIND` or `--refetch URL` | Re-fetch matching pages; the new manifest line supersedes the old |
| `rpol-scrape reset --kind KIND` | Restart one kind: appends a "superseded" line for its entries, **never deletes files** |
| `--retry-failed` | Re-queue entries whose last status was not 200 |

Failures are recorded, not fatal: a 5xx, redirect or timeout is logged with its status (0 for network errors) and **skipped on later runs until `--retry-failed`**, so one permanently bad URL is not hit on every run. `status` shows the failed count. A failure on the game page before the game folder exists is only logged and stays pending. Hard stops (abort the whole run): the logged-in marker is missing (session expired, tell the user to refresh the cookie), HTTP 429 after back-off, or three consecutive failures.

## 3. Module layout

| Module | Job |
| --- | --- |
| `config.py` | Game id (argument, `RPOL_GAME`, config file), paths, delay, limits |
| `cookies.py` (exists) | Read `uid` and `read` from the cookie file |
| `safety.py` (exists) | URL allowlist |
| `client.py` | The single fetch function: headers, pacing, back-off, login check, status handling |
| `store.py` | Raw file writes, manifest read/append, canonical URL keys |
| `discover.py` | Pure functions: saved HTML in, list of `(kind, url)` out |
| `plan.py` | Builds the frontier from seeds plus manifest plus `discover` |
| `cli.py` | `run`, `status`, `reset`, `--dry-run` |

`discover.py` and `plan.py` are pure and are tested with fixtures. `http.py` is tested against a local fake server.

## 4. Milestones and stop points

### M0: Foundations and resume

**Status (Nov 19, 2026): built; 64 unit and fake-server tests pass; waiting for STOP 1.** Module `http.py` became `client.py` (avoids confusion with the standard library). Added after review (Nov 20): `login` (Chrome profile plus cookie capture), `games` (list from the saved home page), `--game` taking an id or a name, a numbered menu when `--game` is omitted, a Getting started guide in the README, and a test guard that blocks any non-loopback connection and any use of the real cookie file (an earlier test had made one real home-page request). Added beyond the plan: a base-URL guard (HTTPS rpol.net, or loopback HTTP for tests only); discovered links outside the allowlist are skipped with a log line instead of aborting the run; exit codes 2 config, 3 login expired, 4 rate-limited, 5 repeated failures; the game folder name comes from the game page `<title>` (the exact title markup is unverified, so check it at STOP 1; `--game-name` overrides it).

Build: config, `http.py` (pacing, login check, allowlist, back-off), `store.py`, `plan.py` with seeds only (home page and game page), the `slug` function and key builder, `status`, `--max-requests`, `--dry-run`, `STOP` file, `reset`.

Tests (no real site):
- slug: special characters, emoji, very long and empty titles, determinism, no `/` or NUL.
- key: two URLs differing only in `date` give the same key; a renamed thread reuses its existing folder.
- manifest: last line wins, truncated last line ignored, atomic write.
- resume: a local fake server; run with `--max-requests 1`, run again, assert no URL fetched twice.
- kill mid-run: terminate between request and manifest append; the re-run fetches that URL again and the store is consistent.
- login check: a response without the logout link aborts the run and writes nothing as content.
- allowlist: a link to `login.cgi` is never requested even if present in a page.

**STOP 1: manual check.** Commands are in the README ("Running the scraper"). Run for real with `--max-requests 3`. Verify: files and manifest look right (names, folders, home page under `_account/`); the same page fetched with two `date` values has identical content; the home and game pages saved match the browser; `status` is accurate; a second run fetches nothing new; `--dry-run` matches expectations; the `read` cookie was sent and the browser's unread markers did not change.

### M1: Thread lists and inventory

**Status (Nov 20, 2026): built and tested on fixtures and on the real saved public list page 1 (25 rows, all parsed, page 2 and the filter link discovered); waiting for the rest of STOP 2.** Differences from the plan: the private list is a seed (fixed URL) rather than discovered; the inventory is the `inventory` command (table or `--json`) with built-in checks (missing pages against the "Page: X of Y" bar, duplicate thread ids, rows whose details text is not understood); the group filter page is saved as `pages/group-filter.html`; closed and notice flags come straight from the list. **First real private list (Nov 20):** the parser needed fixes. Rows have no "Last reply:" label, the list items are unclosed so rows nest, and the page carries `markread=1` GET links (now denied by the allowlist). After the fixes all rows parse with no `CHECK` lines, and the count matches the browser. Reply counts are one less than the last message number (the first post is not a reply); one thread differed by 2, probably a deleted post (unverified). Tasks for the game wait until the game page has created the game folder, then run in the same run.

Build: discovery of next list pages (`threadpage=N`), the private list, and the group filter page. An inventory table (derived, not stored): thread id, `date` value, title, group, reply count, public or private, from the list rows.

Tests: parse fixtures for list pages (notice rows, no-reply rows, multiple pages); next-page link detection; private rows with several recipients.

**STOP 2: manual check.** Run `rpol-scrape --game <name> run --max-requests 10`, then `rpol-scrape --game <name> inventory`. Fetch all list pages. Compare counts and a sample of titles and reply counts with the browser. Resolve the threads-per-page and private-list paging questions in `rpol-site-structure.md`. Look at the earlier 41 versus 45 private-thread discrepancy.

### M2: One thread, end to end

**Status (Nov 20, 2026): built and tested on generated pages in the real structure; the whole-thread view is verified on one real page (8 messages, matching the list's reply count + 1); the paged view is untested on the real site; waiting for STOP 3.** New: `run --thread TI[,TI] [--scope public|private] [--mode all|paged]`, `check [--thread TI]` (message counts and numbering, gaps, pages against the page bar, 25 posts on every page except page 1 (which holds the remainder and may be short), count against the list's replies + 1, and whether the two modes agree message by message), per-request `elapsed` in the manifest, thread pages stored as `threads/<scope>/<ti>-<title>/all.html` or `p<nnn>.html` (the folder slug is chosen once). Paged mode follows the `msgpage` links of each saved page (no `show=all` links, no other threads), and a saved whole-thread page follows nothing. Only the explicitly chosen threads are fetched in M2; fetching every thread is M3.

Build: thread page fetching for a single chosen thread id, in both modes: `show=all` and page by page. Discovery of the `msgpage` links. Message count and number checks from the page (header count, sequential `msg #`).

Tests: fixtures for a one-page thread, a multi-page thread, a thread with edits and private lines.

**STOP 3: manual check.** Commands (placeholders: `<short>` an open thread of one page, `<long>` a thread of many pages, `<N>` the game): `rpol-scrape --game <N> run --thread <short> --mode all`, then `--mode paged`; then `run --thread <long> --mode paged --max-requests 60` and `--mode all`; then `rpol-scrape --game <N> check` (it lists every saved thread, with request count, bytes and seconds per mode). Pick a short open thread, then a long one. Fetch both modes. Compare: messages parsed against the header count, last message number, response size and time for `show=all`. **Decide paged versus `show=all`** and record it in the design doc.

### M3: All public threads

**Status (Nov 20, 2026): built and tested on generated pages; waiting for STOP 4.** New: `run --all-threads [--mode all|paged] [--max-requests N]` (public only; needs the list pages saved first). Each thread is requested with `show=all` first. The response is set aside as `all-unusable.html` (manifest note `unusable: <reason>`) and the thread is fetched page by page instead when it has no messages, has no whole-thread marker, or its last `msg #` is more than 3 below the list's replies + 1. A failed request on a thread with 900 or more expected messages also falls back. The choice is derived from the manifest, so a restart makes the same choice and nothing is repeated. `status` now shows threads saved against the inventory and lists every consistency item. Progress lines read `[done/queued]`. What a real failed `show=all` looks like is unknown; the detection covers the likely signs. Edge case for STOP 4: a thread with over 1000 replies (supplied by the user, from another game).

Build: queue every public thread from the inventory; fetch by the chosen mode; progress reporting; per-thread consistency check (`replies + 1` against messages found, number continuity); consistency failures listed by `status`.

**STOP 4: manual check.** First run with `--max-requests 25`, then check the sample. Then the full run, in chunks (for example 200 requests) with a look at `status` between chunks. Verify totals against the list; investigate every consistency failure; spot-check three threads against the browser, including the oldest and one with the GM posting as a character.

### M4: Private threads

**Status (Nov 21, 2026): built and tested on generated pages; waiting for STOP 5.** `run --all-threads --scope private` (or `--scope both`) fetches every private thread in the inventory with the same fallback, ordering and checks as public threads, using each thread's own `priv=1` and `ci` URL; files go under `threads/private/<ti>-<title>/`. The allowlist now also refuses any URL containing `download` or `delete`. `status` shows threads saved per scope and a line "forbidden URLs ... in the manifests: N", which must read 0 (this is the STOP 5 check that Delete Thread and Download were never requested). The private thread page markup is assumed to match the public one; to be verified at STOP 5.

Build: private thread fetching (`priv=1`, `ci`), same checks, message numbering restarts.

**STOP 5: manual check.** One thread first, then all. Private content is sensitive: verify only that structure and counts match, and that **Delete Thread and Download were never requested** (check the manifest URLs).

### M5: Supporting pages

**Status (Nov 21, 2026): built and tested on generated pages; waiting for STOP 6. The markup of every one of these pages is unverified; discovery reads link addresses only.** `run --supporting` (opt-in, so the default run is unchanged) fetches: game information, cast, your character details (`profile.cgi`), dice roller and log, scratchpad (5 fixed addresses), then finds from them: a description page and an information page for every character on the cast page (the cast is the authority: characters seen only in thread posts are deleted ones, whose description page just says "no longer exists", so they are not fetched), each map linked from game information, and each rolls page linked from your character details (these need their `timestamp`). Files go in `pages/` as `game-info.html`, `cast.html`, `character-desc-<ci>-<name>.html`, `character-info-<ci>-<name>.html`, `map-<id>-<name>.html`, `rolls-<ci>-<timestamp>.html`, and so on (the label is chosen once). Links containing delete, download, logout or markread are never followed. `rpol-scrape characters` lists every character seen in the saved threads against the cast, with post and thread counts and the name used on the posts, so deleted characters keep their names (status "deleted"); posts with no character id at all are listed by name. `relabel` renames character files whose label is a link word or differs between a character's two files (a repair tool for early runs; not needed in normal use). **Maps:** the "Game Map" link has no `gamemap` parameter (that is the main map: `gameinfo.php?action=viewmap&gi=<gi>`). The map page has a drop-down (a POST form on the site) listing other maps; each option except "main" is requested with a plain GET `&gamemap=<value>` (unverified that GET works). A game without a map has an empty drop-down and no image, so nothing more is found. **Rolls:** the "rolls" link on your own posts shows the same page whatever its timestamp, so it is saved once per character (the `timestamp` is no longer part of the key). **Images (opt-in, `run --images`):** every `http(s)` image that a saved page refers to is fetched once into `images/<host>/<hash>-<name>`, relative addresses resolved against their page, same-site `/images/...` furniture left out (portraits, the map and images inside posts stay). Other hosts are allowed for images only, with safeguards: public addresses only (no localhost, private, link-local or internal names, also checked after DNS lookup and on each redirect), ports 80 and 443, at most 3 redirects, image content types only, at most 25 MB, no site cookies sent elsewhere. A dead link is recorded as failed and does not stop the run or count toward the failure limit. `rpol-scrape images` lists the addresses by host and how many are fetched (no requests). The dice log's own paging (if any) is not followed yet.

Build: cast, game information, character descriptions (by `ci` from the cast and from post links), the viewer's character details, dice roller and log, the rolls page, map, scratchpad, plus images (portraits, map) if referenced.

**STOP 6: manual check.** Compare each page type with the browser; confirm nothing requested is outside the allowlist; record in the structure doc which pages exist.

### M6: RUBB sources (one request per post)

**Status (Nov 21, 2026): built and tested on generated pages; waiting for STOP 7. Unverified on the real site: the exact text of the quote wrapper, whether the edit form has a leading newline, and whether the form page carries the site menu.** `rpol-scrape sources [--thread TI[,TI]] [--scope public|private|both] [--max-requests N] [--dry-run] [--retry-failed]` plans from the saved thread pages (the whole-thread copy when there is one) and writes `sources.jsonl` in each thread's folder, one line per post, append-only, last line wins, a torn last line ignored (and a new line started after it). Per post: the "edit" link when the post has one (yours, any thread), else the "quote" link in an open thread, else no request and a line `status: none` with the reason (another author's post in a closed thread; no link; the same number on two different messages). Open or closed comes from the thread list. A line holds `msg`, `via`, `url`, `status` (`ok`, `none`, or `no-source` when the form had no textarea, with the page's visible text as `reason`), `source` (textarea text, HTML-unescaped, one leading newline dropped), `subject` (when the form has one), and `post_author` on every line. A quote form's text has the wrapper, leading blank lines and trailing white space removed (verified at STOP 7); a `none` line is requested later if a way appears. A transient failure (HTTP error, network) writes nothing, so the next run asks again; `no-source` is asked again only with `--retry-failed`. Only `message.cgi` links with the parameters gi, ti, mi, q, priv, pos, reply, subject, ci are ever requested (never `action=delete` or anything else); the scraper never POSTs. The form page is checked for a login form (password field) rather than the site menu. On the probed game a dry run counts a request per post that has a form (about an hour or more at the default 2 s pace) for public and private threads together.

Build: a separate stage writing `sources.jsonl` inside each thread folder, append-only, one line per message. Own posts via the edit link, other authors via the quote link on open threads, nothing for the rest (flagged for HTML-to-RUBB fallback in the build step). Resume by reading each file's message numbers.

Tests: append-only resume, truncated last line, unescaping the textarea, stripping the quote wrapper.

**STOP 7: manual check (pilot).** One short open thread. Compare source text with the rendered post for a sample, including quotes, spoilers, private lines and rolls. Confirm no POST was made and no state changed (no new edits visible).

**STOP 8: manual check (full run).** Chunked runs, with a look at request counts, failures and the share of posts with no source (closed threads, other authors).

### M7: Incremental update and hardening

**Status (Nov 21, 2026): built and tested on generated pages; waiting for STOP 9.** `rpol-scrape update [--scope public|private|both] [--max-requests N (default 50)] [--no-lists] [--supporting] [--images] [--dry-run]`: (1) fetches every thread list page again; (2) compares each saved thread page with the list's reply count and last reply (every fetched page now records both in its manifest ids as `expect` and `last`; pages saved before M7 have only `expect`, so they are compared on the count alone) and fetches again only the pages that are behind, plus threads that are new. A whole-thread copy is one page. For a thread kept page by page, when page 1 is behind every page is behind (boundaries shift); after page 1 is refreshed, pages saved before it are still behind, so a stopped update continues exactly where it stopped. The previous copy of a changed page stays as `name@stamp`. (3) With `--supporting` the five fixed supporting pages are fetched again, and with `--images` new images are fetched. Nothing about the update is stored: it is all derived from the manifest, so `update --no-lists` continues a stopped run. `--dry-run` lists what the saved lists say is behind (no requests). Not noticed: a post that was only edited (the list does not change). A page found again by discovery that is already saved is no longer queued again (this also affects `run --refetch <url>`: only that page is fetched). `sources` now also requests a post that was noted as not obtainable when there is a way now (the thread was reopened). `rpol-scrape report [--json]` (no requests): per scope the threads listed, saved, behind and not saved, posts, consistency items; post sources collected against not obtainable, with the reasons (these are the posts to build from the rendered HTML); characters seen and deleted; pages saved and failed; manifest statuses and the mean seconds per page against the delay setting; and a list of gaps. **Request rate:** the STOP 4 to STOP 8 runs used a delay of 2 s per request and none stopped on HTTP 429 (the client waits and retries a 429 before it stops with exit code 4; a retry that succeeded is not recorded anywhere, so a few may have happened); `report` shows the failure statuses and the mean time per page. The tolerance of the site is not published, so 2 s stays the default and nothing is tuned upwards. **Not done:** the dice-roller log is saved as the one page it is; its own paging is not followed (no evidence it pages).

Build: refresh mode (re-fetch the thread list; re-fetch last pages of threads whose reply count or last post changed; new messages only for sources), a completion report, request-rate settings checked against the site's tolerance, optional archive of the dice log.

**STOP 9: final review.** A re-run on an unchanged game fetches almost nothing; a report lists coverage and gaps; update the design doc and structure doc.

## 5. Test strategy

- **Unit:** `discover`, `plan`, `store` with fixtures in `python/tests/fixtures/` (edited samples, no real private content).
- **Integration:** a local fake server (standard library `http.server`) serving fixture pages, used for pacing, back-off, login-expiry, resume and kill tests. No test touches rpol.net.
- **Real-site checks** happen only at the STOP points, by the user's command, with a request budget.

## 6. Open decisions

- Paged versus `show=all` (decided at STOP 3).
- Request delay for a full run (the probe used 2 seconds; revisit at M3).
- Whether the sources stage runs per thread alongside the page stage or after all pages (default: after).
- Decided (Nov 18, 2026): ids as identity, slugs as labels, folder per thread and character, `date` excluded from the key (to verify at STOP 1).
