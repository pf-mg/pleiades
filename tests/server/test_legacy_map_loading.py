import logging

from server.legacy.config import load_legacy_map, read_setting


def test_missing_file_means_no_fallback(tmp_path):
    assert load_legacy_map(tmp_path / "absent.json") == {}


def test_invalid_json_means_no_fallback(tmp_path):
    p = tmp_path / "m.json"
    p.write_text("{not json", encoding="utf-8")
    assert load_legacy_map(p) == {}


def test_valid_mapping_loaded(tmp_path):
    p = tmp_path / "m.json"
    p.write_text('{"SYN_NEW": "SYN_OLD", "BAD": 3}', encoding="utf-8")
    assert load_legacy_map(p) == {"SYN_NEW": "SYN_OLD"}


def test_new_wins_over_legacy():
    env = {"SYN_NEW": "n", "SYN_OLD": "o"}
    assert read_setting("SYN_NEW", {"SYN_NEW": "SYN_OLD"}, env) == "n"


def test_legacy_fallback_warns_with_new_name_only(caplog):
    with caplog.at_level(logging.WARNING):
        value = read_setting("SYN_NEW", {"SYN_NEW": "SYN_OLD"}, {"SYN_OLD": "o"})
    assert value == "o"
    assert "SYN_NEW" in caplog.text and "SYN_OLD" not in caplog.text


def test_default_none_without_mapping():
    assert read_setting("SYN_NEW", {}, {"SYN_OLD": "o"}) is None
