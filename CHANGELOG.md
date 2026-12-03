# Changelog

All notable changes are listed here, newest first. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.1.0] - not yet released

First public version. Everything below is new in it.

### Scraper (`rpol-scrape`)

- Log in once with a separate browser profile (`login`), or by hand; the cookie file stays outside the repository. `--profile` chooses the profile folder.
- Read-only, paced collection of one game: thread lists, every public and private thread (whole-thread view, with page-by-page as the fallback for very long threads), supporting pages (game information, cast, characters, map, dice roller, your rolls, ScratchPad) and images.
- The original RUBB text of each post from the site's edit and quote forms (`sources`), one request per post, resumable.
- `update` for later runs: only new or changed threads.
- Resumable by design: a manifest of every saved page, a request budget per run, a stop file, back-off on "429", a stop after repeated failures.
- Read-only commands to see where you are: `status`, `report`, `inventory`, `check`, `characters`, `images`.
- A strict allowlist of readable pages; nothing that posts, deletes, marks read or logs out can be requested.
- `RPOL_BASE_URL` points both programs at another site address, accepted only for rpol.net or a loopback address (used by the demo and the tests).

### Build (`rpol-build`)

- Records from the saved files (`parse`), checked against the scraper's counts (`check`).
- Posts without a RUBB source are converted from the site's HTML to RUBB where a render check shows an exact match (`convert`); the rest stay as the site's HTML. Diagnostics: `survey`, `catalogue`.
- One TiddlyWiki file per game with the RUBB plugin: a tiddler per thread, post, author box and text, a page per character, the supporting pages, the dice log, embedded images, a start page, views, saved filters, "Private to" names and a navigation bar. Private content is tagged and reported.
- Choosing what goes in: threads, scopes, exclusions, image limits, output name; a report beside every wiki; identical output for identical records.

### Documentation

- A documentation wiki (this one) with a quickstart, manuals for both programs, a guide to the archive wiki, and responsible-use guidance.
- A demo: an invented game on a local stand-in site, the real programs run against it, recorded transcripts and pictures, and the demo archive built from it.

[Unreleased]: https://github.com/mMerlin/rpol_game_archiver/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/mMerlin/rpol_game_archiver/releases/tag/v0.1.0
