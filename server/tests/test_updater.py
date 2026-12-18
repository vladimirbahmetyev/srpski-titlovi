"""Обновления: сравнение версий и «вы обновились» после перезапуска."""

import json

import updater


def make(tmp_path, version, settings=None):
    if settings is not None:
        (tmp_path / "settings.json").write_text(json.dumps(settings), "utf-8")
    return updater.Updater(tmp_path, tmp_path, version, notify=lambda t: None, refresh=lambda: None,
                           is_busy=lambda: False, quit_app=lambda: None)


def test_parse_version():
    assert updater.parse_version("0.4.10") > updater.parse_version("0.4.9")
    assert updater.parse_version("1.0.0") > updater.parse_version("0.99.99")


def test_first_start_is_not_an_update(tmp_path):
    assert make(tmp_path, "0.4.9").updated_from() is None
    assert json.loads((tmp_path / "settings.json").read_text("utf-8"))["last_version"] == "0.4.9"


def test_version_grew_is_an_update_once(tmp_path):
    assert make(tmp_path, "0.4.9", {"last_version": "0.4.8"}).updated_from() == "0.4.8"
    assert make(tmp_path, "0.4.9").updated_from() is None          # следующий запуск — уже нет


def test_same_version_is_not_an_update(tmp_path):
    assert make(tmp_path, "0.4.9", {"last_version": "0.4.9"}).updated_from() is None


def test_downgrade_is_not_an_update(tmp_path):
    assert make(tmp_path, "0.4.8", {"last_version": "0.4.9"}).updated_from() is None
    assert json.loads((tmp_path / "settings.json").read_text("utf-8"))["last_version"] == "0.4.8"


def test_other_settings_kept(tmp_path):
    make(tmp_path, "0.4.9", {"auto_update": False, "last_version": "0.4.8"}).updated_from()
    saved = json.loads((tmp_path / "settings.json").read_text("utf-8"))
    assert saved["auto_update"] is False
