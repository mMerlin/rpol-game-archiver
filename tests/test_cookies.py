import pytest
from rpol_scrape import cookies


def test_parse_splits_pairs_and_keeps_equals_in_value():
    assert cookies.parse("a=1; b=x=y ; junk") == {"a": "1", "b": "x=y"}


def test_header_sends_uid_and_read_only():
    jar = {"uid": "U", "read": "R", "tz": "-6", "cf_clearance": "C"}
    assert cookies.header_for(jar) == "uid=U; read=R"


def test_header_reports_missing_names_not_values():
    with pytest.raises(KeyError) as e:
        cookies.header_for({"uid": "SECRET"})
    assert "read" in str(e.value) and "SECRET" not in str(e.value)
