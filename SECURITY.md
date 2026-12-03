# Security policy

## Reporting a vulnerability

Please report security problems privately, not in a public issue: use **GitHub's private vulnerability reporting** (the *Security* tab of the repository, then *Report a vulnerability*). Say what you found, how to reproduce it (with invented data, never real cookies or posts) and what you think the impact is. You will get a reply as soon as the maintainer can manage; this is a small, spare-time project.

## Supported versions

Only the latest release is supported.

## What matters most here

The programs handle a login session and other people's writing, so these are the areas where a report is most useful:

- **The session cookies.** `rpol-scrape login` stores them in a file with mode 600 in a folder with mode 700, and never prints them. They must never reach a log, an error message, an archive or a different host.
- **The read-only guarantee.** The scraper must never send anything but GET requests, and only to the pages on its allowlist (`src/rpol_scrape/safety.py`). Anything that makes it request a delete, logout, download or mark-read address is a bug.
- **Image downloads.** Images may live on other hosts. The scraper fetches only public addresses over ports 80 and 443, follows a limited number of redirects, accepts only image content types up to a size limit, and sends no site cookies elsewhere. A way around any of those limits is a vulnerability.
- **The wiki output.** Posts are other people's HTML. The build rewrites links and removes script and style elements, form controls and event handler attributes. A way to get script to run from a post is a vulnerability.
- **The login helper.** It drives a separate browser profile through a debug port bound to the loopback address only.

Out of scope: the rpol.net site itself, TiddlyWiki and other third-party software (report those to their own projects), and what people do with an archive they have made (see *Responsible use* in the documentation).
