import pytest
from rpol_scrape.safety import is_allowed


@pytest.mark.parametrize("url", [
    "https://rpol.net/",
    "https://rpol.net/game.php?gi=1&date=1&threadpage=2",
    "https://rpol.net/display.cgi?gi=1&ti=2&date=3&msgpage=&show=all",
    "https://rpol.net/private.cgi?gi=1",
    "https://rpol.net/message.cgi?gi=1&ti=2&mi=3&priv=&pos=",
    "https://rpol.net/usermodules/diceroller.cgi?gi=1",
])
def test_allowed(url):
    assert is_allowed(url)


@pytest.mark.parametrize("url", [
    "https://rpol.net/login.cgi?specialaction=logout",
    "http://rpol.net/game.php?gi=1",
    "https://example.com/game.php?gi=1",
    "https://rpol.net/display.cgi?gi=1&delete=1",
    "https://rpol.net/unknown.cgi",
])
def test_denied(url):
    assert not is_allowed(url)
