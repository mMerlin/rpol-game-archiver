import pytest

from rpol_scrape import cli, games, runner
from rpol_scrape.client import Client

HOME = """<html><title>Welcome</title><a href="/login.cgi?specialaction=logout">x</a>
<a href="/game.php?gi=10001&amp;date=1636501175" title='Last posted message: 23:39 Last read message: 23:39'>Seven Seas</a>
<a href="/game.php?gi=10002&amp;date=1789416731" title="Last posted: x">Quest: Maps &amp; More</a>
<a href="/game.php?gi=10002"><span class='red'><b>163</b></span></a>
<a href="/game.php?gi=10003">Harbor: North</a>
<a href="/game.php?gi=10004&amp;date=5" title='Last posted message: 1'>Harbor: South</a>
<a href="/game.php?gi=10005&amp;date=1" title='Deleted Game, Last message: 01:31'>Old Wine</a>
<a href="/gameinfo.php?gi=9">not a game link</a>
</html>"""


def test_parse_games_names_dedupe_deleted_and_unescape():
    g = games.parse_games(HOME.encode())
    assert [x.gi for x in g] == ["10001", "10002", "10003", "10004", "10005"]
    assert g[1].name == "Quest: Maps & More"  # entity unescaped; the count-only link skipped
    assert [x.deleted for x in g] == [False, False, False, False, True]
    assert "Last posted" in g[0].note


def test_find_by_id_exact_name_and_substring():
    g = games.parse_games(HOME.encode())
    assert [x.gi for x in games.find("10002", g)] == ["10002"]
    assert [x.gi for x in games.find("seven seas", g)] == ["10001"]
    assert [x.gi for x in games.find("maps", g)] == ["10002"]
    assert len(games.find("harbor", g)) == 2
    assert games.find("nothing", g) == []


@pytest.fixture
def home_site(site):
    site.pages["/"] = site.pages["/"].replace("</html>", HOME.split("</title>")[1])
    return site


def test_games_command_fetches_once_then_uses_saved_page(cfg, home_site, capsys):
    cfg.cookie_file.write_text("uid=U; read=R")
    a = cli._parser().parse_args(["games"])
    assert cli.cmd_games(cfg, a) == 0
    assert cli.cmd_games(cfg, a) == 0
    out = capsys.readouterr().out
    assert "Quest: Maps & More" in out and "(deleted)" in out
    assert home_site.paths() == ["/"]  # second call read the saved copy
    a.refresh = True
    cli.cmd_games(cfg, a)
    assert home_site.paths() == ["/", "/"]


def test_choose_game_by_id_needs_no_home_page(cfg, home_site):
    assert cli.choose_game(cfg, "10002") and cfg.game == "10002"
    assert home_site.requests == []


def test_choose_game_by_name_unique_ambiguous_and_missing(cfg, home_site):
    cfg.cookie_file.write_text("uid=U; read=R")
    logs = []
    assert cli.choose_game(cfg, "maps", log=logs.append) and cfg.game == "10002"
    cfg.game = ""
    assert not cli.choose_game(cfg, "harbor", log=logs.append) and cfg.game == ""
    assert sum("Harbor" in l for l in logs) == 2
    assert not cli.choose_game(cfg, "zzz", log=logs.append)
    assert any("no game matches" in l for l in logs)
    assert home_site.paths() == ["/"]


def test_choose_game_menu_and_non_interactive(cfg, home_site):
    cfg.cookie_file.write_text("uid=U; read=R")
    logs = []
    assert not cli.choose_game(cfg, None, log=logs.append, tty=False)
    assert any("no game chosen" in l for l in logs)
    assert cli.choose_game(cfg, None, log=logs.append, tty=True, ask=lambda p: "2")
    assert cfg.game == "10002"
    cfg.game = ""
    assert not cli.choose_game(cfg, None, log=logs.append, tty=True, ask=lambda p: "99")


def test_dry_run_with_a_name_never_fetches(cfg, home_site):
    logs = []
    assert not cli.choose_game(cfg, "maps", allow_fetch=False, log=logs.append)
    assert home_site.requests == [] and any("run `rpol-scrape games` first" in l for l in logs)


def test_name_choice_then_normal_run(cfg, home_site):
    cfg.cookie_file.write_text("uid=U; read=R")
    assert cli.choose_game(cfg, "Seven Seas") is True
    assert cfg.game == "10001"
