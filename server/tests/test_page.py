"""Страница программы (guide.html через сервер), защита по Host и один экземпляр на порт."""

import socket
import sys
import urllib.error
import urllib.request

import pytest

import server
from conftest import BASE


def raw(path, headers=None):
    req = urllib.request.Request(BASE + path, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.headers.get("Content-Type"), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type"), e.read()


def test_page_served_at_root():
    code, ctype, body = raw("/")
    assert code == 200 and ctype.startswith("text/html")
    assert b"Srpski titlovi" in body and b"extension/i18n.js" in body


@pytest.mark.parametrize("path, ctype", [("/extension/i18n.js", "text/javascript"),
                                         ("/extension/icons/icon128.png", "image/png")])
def test_page_assets(path, ctype):
    code, got, body = raw(path)
    assert code == 200 and got.startswith(ctype) and body


def test_only_whitelisted_files():
    for path in ("/server.py", "/extension/manifest.json", "/../server/server.py", "/guide.html/.."):
        assert raw(path)[0] == 404, path


def test_foreign_host_is_refused():
    """DNS rebinding: чужой сайт, указавший свой домен на 127.0.0.1, не читает список видео."""
    for path in ("/jobs", "/", "/health"):
        assert raw(path, {"Host": f"evil.example:{server.PORT}"})[0] == 403, path
    assert raw("/health", {"Host": f"localhost:{server.PORT}"})[0] == 200


def test_app_info(api):
    code, info = api.get("/app/info")
    assert code == 200
    assert info["version"] == server.VERSION
    assert info["ext_path"].endswith("extension")
    assert info["extension_seen"] is False


def test_extension_seen_after_request_from_extension(api):
    server.EXT_SEEN.unlink(missing_ok=True)
    raw("/health", {"Origin": "chrome-extension://abcdef"})
    assert api.get("/app/info")[1]["extension_seen"] is True
    server.EXT_SEEN.unlink()


@pytest.mark.skipif(sys.platform != "win32", reason="SO_REUSEADDR на Windows разрешает двойной bind")
def test_second_instance_cannot_take_the_port():
    with pytest.raises(OSError):
        server._Server((server.HOST, server.PORT), server.Handler)


def test_port_taken_by_plain_socket_is_detected():
    s = socket.socket()
    s.bind((server.HOST, 0))
    s.listen()
    try:
        with pytest.raises(OSError):
            server._Server((server.HOST, s.getsockname()[1]), server.Handler)
    finally:
        s.close()
