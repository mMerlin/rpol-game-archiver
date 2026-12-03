# Third-party software

This project is MIT licensed (see [LICENSE](LICENSE)). It uses, and in two cases bundles, the software below, each under its own licence. This is a reading of those licences, not legal advice.

## TiddlyWiki (bundled in every archive and in the documentation wiki)

The wiki files the build makes, and the documentation wiki, contain TiddlyWiki 5, licensed under the BSD 3-Clause licence. Its notice is kept inside every wiki file (the tiddler `$:/core/copyright.txt`) and reproduced here as that licence requires:

```
TiddlyWiki created by Jeremy Ruston, (jeremy [at] jermolene [dot] com)

Copyright (c) 2004-2007, Jeremy Ruston
Copyright (c) 2007-2025, UnaMesa Association
All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

* Redistributions of source code must retain the above copyright notice, this
  list of conditions and the following disclaimer.

* Redistributions in binary form must reproduce the above copyright notice,
  this list of conditions and the following disclaimer in the documentation
  and/or other materials provided with the distribution.

* Neither the name of the copyright holder nor the names of its
  contributors may be used to endorse or promote products derived from
  this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS 'AS IS'
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

The core also contains the Stanford JavaScript Crypto Library (SJCL), available under the BSD 2-Clause or GNU GPL 2.0 licence; its notice is in the core (`$:/library/sjcl.js/license`).

This project is not made, endorsed or supported by the TiddlyWiki project or the UnaMesa Association. Their names are used only to say what the software is. TiddlyWiki: <https://tiddlywiki.com/>.

## RUBB plugin (bundled in every archive)

`src/rpol_build/data/TiddlyWiki-rubb.html` is TiddlyWiki with the RUBB plugin (`$:/plugins/philduby/rubb`, version 0.0.48 at the time of writing), which renders RPoL post markup. It is written by the author of this project and licensed under the MIT licence. Home: <https://github.com/mMerlin/tw5-rpol-rubb>; live demonstration: <https://mmerlin.github.io/tw5-rpol-rubb/>.

## Installed from other places (not bundled)

| Software | Used for | Licence |
| --- | --- | --- |
| requests | the scraper's requests | Apache-2.0 |
| Beautiful Soup 4 | reading saved pages | MIT |
| lxml | faster page parsing | BSD-3-Clause |
| websocket-client | the login helper's browser connection | Apache-2.0 |
| pytest (development only) | the tests | MIT |
| TiddlyWiki (npm package `tiddlywiki`) | the command line tool that builds the wiki | BSD-3-Clause |
| Python, Node.js, Chrome or Chromium | running the tools, the login helper | their own licences |

These are installed by `pip` and `npm` and are not shipped in this repository; their licences are in their own packages.

The documentation wiki also includes TiddlyWiki's Markdown plugin, which contains markdown-it (MIT licence, Copyright (c) 2014 Vitaly Puzrin, Alex Kocharin) and some small markdown-it extensions. The plugin carries its own licence notice inside the wiki file.

## RPoL

"RPoL" is the site rpol.net. This project is independent of it and is not affiliated with it. The content saved from the site belongs to its authors and falls under RPoL's rules: see *Responsible use* in the documentation.
