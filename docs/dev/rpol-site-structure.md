# RPoL site structure (rpol.net, RuBB)

Generic notes on how rpol.net pages are laid out, as seen by a logged-in player. Applies to any game; examples use placeholders (`<gi>` game id, `<ti>` thread id, `<ci>` character id). Observed by browsing with plain GET requests; nothing here needed a form submission. Game-specific counts and names are deliberately left out.

## Access and tooling

- **Login:** pages are reached with the player's session cookie (see `scraper-design.md` section 3). Logged-in pages contain the link `/login.cgi?specialaction=logout`; use it as the logged-in marker, and never request it.
- **Time zone:** timestamps are shown in the viewer's time zone setting and have no year on some pages.
- **Page chrome:** every page repeats the same navigation, sidebar and a footer line ("RuBB update N ... Generated in ..."). Strip it when extracting.
- **Rendering timing (browser automation only):** a page may not be rendered when navigation returns. Wait for the title or URL to match before extracting.
- **Downloads:** a private thread has a "Download" link. In the probed game it returned "Insufficient Access" even in a manual session (possibly because the game is archived). Do not rely on it; scrape the HTML views.

## Limits imposed by the site

| Item | Limit | Status |
| --- | --- | --- |
| Posts per thread page | 25 | Confirmed |
| Threads per list page | 25 | Confirmed on a full public list page (a 29-thread game showed 25, then the rest); paged with `threadpage=N`. Page size of the private list is unknown |
| Private thread list | One page in the probed game, with a few dozen threads and no page bar | Check for paging in larger games |
| Dice log | May not cover the whole game; in the probed game it started well after the game did. Cause unknown (a cap on stored rolls or bytes seems likelier than a date cutoff) | Untested |
| Whole-thread view (`show=all`) | Documented by RPoL: fails above about 1000 messages | A thread with just under 500 messages was fetched in about 2 s; paged view is the fallback |

## URL map

All paths are on `https://rpol.net`. `date` is an opaque timestamp that must be copied from a link, not computed.

| Page | URL pattern | Notes |
| --- | --- | --- |
| Game thread list | `/game.php?gi=<gi>` | Pinned notices first, then newest post first. Further pages: `&date=<d>&threadpage=N` (copy from the "next" link) |
| Group filter | `/game.php?gi=<gi>&filter=` | Checkbox grid of thread groups |
| Public thread | `/display.cgi?gi=<gi>&ti=<ti>&date=<d>` | Opens on the **last** page |
| Public thread page N | same plus `&msgpage=N` | Page 1 is the oldest |
| Public thread, whole | same plus `&msgpage=&show=all` | The "[all]" link |
| Private thread list | `/private.cgi?gi=<gi>` | Only threads that include the viewer's character |
| Private thread | `/display.cgi?gi=<gi>&priv=1&ti=<ti>&ci=<ci>&date=<d>` | `priv=1` and `ci` required |
| Private thread, whole | `/display.cgi?gi=<gi>&ti=<ti>&date=<d>&priv=1&ci=<ci>&msgpage=&show=all` | From the "all" link |
| Character details | `/usermodules/profile.cgi?gi=<gi>` | The viewer's own character sheet |
| Character description | `/gameinfo.php?action=viewdescription&gi=<gi>&ci=<ci>` | Linked from every character name |
| Character info | `/gameinfo.php?gi=<gi>&ci=<ci>` | The "Info" link on posts |
| Cast | `/gameinfo.php?action=cast&gi=<gi>` | All characters in the game |
| Game information | `/gameinfo.php?gi=<gi>` | Introduction and user list |
| Dice roller and log | `/usermodules/diceroller.cgi?gi=<gi>` | Roller form plus the game-wide log |
| One character's rolls | `/usermodules/profile.cgi?action=rolls&gi=<gi>&ci=<ci>&timestamp=<t>` | Viewer's own rolls only |
| Map | `/gameinfo.php?action=viewmap&gi=<gi>&gamemap=<m>` | |
| Scratchpad | `/usermodules/profile.cgi?action=spad&gi=<gi>` | The viewer's private notes |
| Message form (edit/quote) | `/message.cgi?...` | A GET opens a form holding the post's source; never POST it. See `scraper-design.md` 5a |

## Thread lists

- Each row has the title, "first" and "last" shortcut links, and a line like "For group X by \<starter> with N replies. Last reply: \<time> by \<character>".
- A thread with no replies shows "Posted: \<time>" instead (format unverified on a real page).
- The page has a line "(Groups 0, 5, 6, D & P) [Filter]" and a bar "Page: X of Y" with Newer/Older links; the filter link is relative (`?gi=<gi>&filter=`).
- Markup (verified on a real public list): rows are `li.odd`/`li.even` after a `li.heading`; inside, `.threadtitle a` (the link carries `ti` and `date`; a `span.notice` marks a notice), `.threadlinks` ("first" and "last"; **"first" is present only when the thread is longer than one page**), `.threadflag` (class `closed` when the thread is closed, `notice` for notices) and `.threaddetails` (group, starter, reply count, last reply). `.threadstate` is empty in the saved sample (unread markers, if any, were not seen).
- Notice threads are pinned to the top; the rest are ordered by latest post.
- Threads belong to a **group** (a single letter or digit); the filter page lists the groups.

## Public threads

- Header: title, starter, group, a "Thread closed" flag, and the page bar ("Page: N of M", newer/older links).
- Paging fills every page except the FIRST: page 1 holds the remainder (it may be short), every later page has exactly 25 messages. When a message is added, every page boundary shifts, so all pages change, not just the last.
- Over about 1,000 messages the whole-thread view is disabled: `show=all` returns a normal page with no messages and the text "Disabled. This thread is over the post limit of 1,000 messages. Viewing all messages has been disabled." (seen on a thread with 1,020 replies; its header has no "all" link). The scraper recognises that text and pages instead. In paged mode such a thread had 1,023 messages shown, numbered up to #1032 with 9 numbers missing (deleted posts, confirmed for one of them).
- Map page: `gameinfo.php?action=viewmap&gi=<gi>` shows the main map image (`./games/<gi>/misc/gamemap.png?<n>`, relative to the page) above a drop-down `select[name=gamemap]` (options `main`, then `0`, `1`... each "Map/Image for group N") in a POST form. A game with no map has an empty drop-down and no image.
- Cast page: each character is a `div.hovershow` row; the first cell holds the name (a link with title "View the character description for <name>", or plain text for some NPCs), then posts, role (player, NPC...) and last-post date. Only current characters are listed.
- A post's author: a current character's name is a link (`span.messageauthor > a`, with `ci`); a deleted character's name is plain text in `span.messageauthor`, and only the portrait link (`a.characterportrait`) carries its `ci`. The class may also be `messageauthor you` on your own posts. Some posts have a name and no id at all (names used by the GM or earlier handles).
- The list count ("with N replies") is only a hint. One thread of the probed game, with just under 500 messages (numbered from 1, none missing), had a list count a little lower than expected (the first post plus the replies): a couple of messages more than counted, cause unknown (the thread had long ended, so not a stale list). Neither the count nor the highest `msg #` is a reliable total; `check` reports this as a `note:`, not a problem, and processing never depends on it.
- A thread opens on its last page; request `msgpage=1` or `show=all` explicitly.
- **Markup (verified on a real whole-thread page):** header `div.threadheader` (`h1` title, `.threaddetails` spans "Posted by X" and "For group G"); `div.topthreadnav` reads "(showing entire thread)" in the whole-thread view; each post is a `div.message` holding an anchor `<a id=N>`, `.messagedetails` (`.messageauthor a` linking `ci`, `.characterdetails` "role, N posts", `.characterbio` tagline lines, and the loose text "Wed 24 Jun 2026 at 01:20"; links in `ul.horizontal-list`) and `.messagecontent` (`.messageheader` list with the quote and reply links and "msg #N", `h2` subject, `div.messagebody#msgN`, with edit notes in `span.systemmessage`). The quote link carries a `pos` parameter. The page bar and the closed marker of the paged view, and what a closed thread's header shows, are **unverified**.
- Each post has a left column with the character name (linking to the description by `ci`), role (player, GM or NPC), running post count, tagline and timestamp, then the message number (`msg #N`), a title (usually "Re: \<thread title>"), the body, and links (PM, rMail, Info, quote, reply). The viewer's own posts also show Rolls, edit and delete.
- Message numbers are sequential within the thread; quote and reply links use them.
- Edited posts end with "This message was last edited by the player at \<time>".
- Inline out-of-character lines appear as "\[Private to \<names>: ...\]". They are visible only to the author and recipients, so an archive from one account holds only those addressed to it.
- The GM can post under another character's name (character spoofing).
- A thread's open or closed state is shown both on the thread page and, as the `closed` class, in the list row, so it is known before any thread is fetched. Most old threads are closed.

## Private threads

- Same layout as public threads, with differences:
  - the URL needs `priv=1` and `ci=<viewer character>`;
  - private thread ids look like a separate numbering from public ones;
  - the header reads "To: \<recipient> / From: \<starter>", and every post carries the same title (no "Re:");
  - **message numbering restarts at #1** in each private thread;
  - text may quote public message numbers; these are plain text, not links.
- **List markup (verified on a real page):** a form (`POST /private.cgi`) containing `li.odd`/`li.even` rows. The `<li>` tags are **never closed**, so an HTML parser nests each row in the previous one; read only each row's own first-matching elements. Each row has `.threadstate` (a `delete` checkbox whose value is the thread id), `.threadtitle a` (link with `priv=1`, `ti`, `ci`, `date`), `.threadlinks` ("first" only for threads longer than one page; "last"), `.threadflag`, and `.threaddetails > div.w-100` holding "private thread by \<starter> with N replies." then "\<time> by \<author>" (no "Last reply:" label) and a `div.overflow-ellipsis` "To: \<names>" (a count prefix such as "[2]" when there are several). With no replies the time is the first post and the author reads "the author".
- The footer holds a legend, a "delete" submit button and a "mark read" link (see the warning below).
- Controls: Post a Reply, Delete Thread (hides it for the viewer) and Download. A scraper must never touch the first two.
- The quote form lists every participant as `privateto <ci>` inputs, which exposes the recipient list.

## State-changing GET links (never follow)

- `game.php?gi=<gi>&markread=1` and `private.cgi?gi=<gi>&markread=1` appear on the list pages and mark everything read for the account. They are plain GET links, so the URL allowlist denies any query containing `markread`.
- `login.cgi?specialaction=logout` ends the session.
- List pages are forms with delete checkboxes and a submit button; never submit them.

## Character sheet, cast and dice

- **Character details:** one long page: an information box (name, tag, post count, biography lines, portrait), the sheet as a monospace block, and free text the player added (history, notes, appearance). The character id appears as `rc=<ci>`; the footer shows the last edit time.
- **Cast:** columns are name, post count, tag and last post; the GM row also has last visited. Rows are grouped as GM, players and NPCs, and a character can move from player to NPC when its player leaves. Dates in the current year carry no year.
- **Dice log:** one unpaginated list under the roller form, newest first, for all characters. Line format: `time: <Character> rolled N successes using NdX with the <system> system with a target of T with rolls of ... <memo>.` The viewer's own rolls end with `[roll=<epoch>.<n>.<ci>]`. Secret rolls show only to their owner. Memos can contain damaged characters where a non-breaking space did not survive.
- A character's Rolls page lists only that character's own rolls, a subset of the log.
- Inline `[roll=<epoch>.<n>.<ci>]` tokens in posts may not occur in older games; see `scraper-design.md` 5b.

## Open questions

- [x] The private list and private threads parse like the public ones (verified at STOP 5 on every private thread). Message numbers restart in each private thread, and the quote and edit links use 0-based numbers there.
- [x] `show=all` stops working over about 1,000 messages: the page says "Disabled. This thread is over the post limit of 1,000 messages" and has no messages or "all" link. Such threads are paged: page 1 may be short, every later page has 25 messages, and all boundaries shift when a post is added. Deleted posts leave gaps in the numbering; the site can render one message twice, or give two different messages the same number and skip the next.
- [ ] What limits the dice log's history?
- [x] Visited and saved (M5): game information, cast, character description and information pages, your character details, map (`gameinfo.php?action=viewmap&gi=<gi>`), scratchpad, dice roller, rolls (a popup with no site menu; the same page for every post). The cast lists only current characters; a deleted character appears only as a name in the post (plain text, no `ci` link).
- [ ] Still open: the dice log's own paging and its history limit; other maps (a POST drop-down; GET `&gamemap=<n>` unverified).
