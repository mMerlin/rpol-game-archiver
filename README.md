# RPoL game archiver

Save an [RPoL](https://rpol.net) play-by-post game you take part in, and build it into **one TiddlyWiki file**: every thread and post, the characters, the supporting pages, the dice log and the images, readable offline and searchable, with the original RUBB text of each post kept for copying.

![A thread of an archive, built from the invented demo game](docs/images/archive.png)

*The demo game, built with these tools. Every post, name and image in it is invented. See the Demo page in the documentation for the whole run.*

Two programs do the work:

- `rpol-scrape` collects the pages with your own logged-in session, with plain read-only requests, slowly and resumably.
- `rpol-build` turns the saved pages into the wiki. It never touches the network.

> **Read this before sharing anything.** The software is free to use under the MIT licence. The archive it produces is made of other people's writing, and it falls under [RPoL's Terms of Use](https://rpol.net/help/?t=faqs&page=tou), not under this licence. Keeping a copy for your own reading is what the terms allow; giving it to anyone, or publishing it, has conditions (above all, the permission of each author). See *Responsible use* in the documentation.

## Documentation

The documentation is a TiddlyWiki: a quickstart, a demo run with real output, a manual page for every command, a guide to the archive wiki, responsible-use guidance and developer notes. It is published at <https://mmerlin.github.io/rpol_game_archiver/> (with the demo archive at [demo.html](https://mmerlin.github.io/rpol_game_archiver/demo.html)). To build it yourself and open it in a browser:

```
python3 docs/build_docs.py        # needs the setup below
# then open docs/_site/index.html
```

## Quick start

You need Python 3.11+, Node.js, Chrome or Chromium, and an rpol.net account that can see the game. Developed on Linux.

```
python3 -m venv .venv && .venv/bin/pip install -e . && (cd node && npm install)
rpol-scrape login                                  # once: log in in the browser window it opens
rpol-scrape games                                  # list your games
rpol-scrape --game "<name>" run --all-threads --max-requests 200    # repeat until done; see the docs
rpol-build --game "<name>" parse && rpol-build --game "<name>" build
```

(Put `.venv/bin` on your path, or type the full path to the two programs. Run them from this folder: saved pages go to `./data`.)

The wiki is written to `data/out/`. The documentation explains every step, the other kinds of page to collect (private threads, supporting pages, images, RUBB sources) and how to update later.

## Layout

| Path | Purpose |
| --- | --- |
| `src/` | the two programs, as one Python distribution (`rpol_scrape`, `rpol_build`); `tests/` holds their tests |
| `node/` | installs the TiddlyWiki command line tool that `rpol-build` runs |
| `src/rpol_build/data/TiddlyWiki-rubb.html` | the base wiki, shipped inside the package: TiddlyWiki with the [RUBB plugin](https://github.com/mMerlin/tw5-rpol-rubb) |
| `docs/` | the documentation wiki sources (`wiki/`), its build script, developer notes (`dev/`) and design history (`history/`) |
| `data/` | what the programs save (not versioned: it holds other people's posts) |

## Contributing and security

See [CONTRIBUTING.md](CONTRIBUTING.md) (the main rule: never put real game content in the repository) and [SECURITY.md](SECURITY.md) (report problems privately). Changes are listed in [CHANGELOG.md](CHANGELOG.md).

## Licence

MIT: see [LICENSE](LICENSE). TiddlyWiki (BSD 3-Clause) and the RUBB plugin (MIT) are bundled in the wikis the tools make: see [THIRD-PARTY.md](THIRD-PARTY.md). This project is not affiliated with RPoL or the TiddlyWiki project.
