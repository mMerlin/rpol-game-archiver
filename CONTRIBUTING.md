# Contributing

Thanks for taking an interest. This is a small tool with a narrow job, so the rules below are mostly about keeping it safe and keeping other people's content out of the repository.

## Ground rules

- **Never put real game content in the repository**: no posts, names, ids, private threads, cookies or screenshots of a real game, not in tests, docs, issues or pull requests. Fixtures and examples are invented (see `docs/demo/` and `tests/`). If an issue needs a real page to reproduce, describe its structure instead and strip the content.
- **The scraper stays read-only.** It only sends GET requests. A new kind of page it may read goes in the allowlist in `src/rpol_scrape/safety.py`, with a test. Nothing that submits a form, deletes, marks read, downloads or logs out is ever allowed.
- **The build stays offline and deterministic.** `rpol-build` makes no requests, and the same records give the same bytes.
- **Be gentle with the site.** Do not raise the default pace, remove the request limits or add parallel fetching. Tests never reach the real site: they use a loopback fake and fail on any other host.
- **Respect the site's terms.** Changes that make it easier to share or publish an archive need extra care: see *Responsible use* in the documentation.

## Setting up

```
git clone https://github.com/mMerlin/rpol_game_archiver.git
cd rpol_game_archiver
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
(cd node && npm install)        # the TiddlyWiki command line tool; tests that need it are skipped without it
.venv/bin/pytest
```

The full suite takes a few minutes: it includes a run of the real programs against the demo site at the real, 2-second pace.

## Making a change

1. Write or update a test first where you can. The suite must pass.
2. Every command line option needs a help text: the option reference in the documentation is generated from them, and a test fails when one is missing.
3. Documentation lives in `docs/wiki/tiddlers/` (and the Markdown files at the top and under `docs/`). Rebuild and check it with `python3 docs/build_docs.py --check` and `python3 docs/build_docs.py`.
4. If you change what the programs print, regenerate the demo transcripts with `python3 docs/demo/make_demo.py` and commit them (a test compares them). The pictures are made with `python3 docs/demo/screenshots.py`.
5. Add a line to `CHANGELOG.md` under *Unreleased*.
6. Keep commits focused, with a message that says why.

See *Development* in the documentation for more.

## Reporting a problem

Open an issue with: what you ran (the command line, with no cookie or personal values), what you expected, and what happened, with the program's output. **Do not paste cookies or archived posts.** For a security problem, see [SECURITY.md](SECURITY.md).

## Licence

By contributing you agree that your contribution is licensed under the project's MIT licence ([LICENSE](LICENSE)).
