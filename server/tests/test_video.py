"""SRT и MP4 с дорожками субтитров (видео — синтетический ролик ffmpeg, без сети)."""

import json
import subprocess
import urllib.error
import urllib.request
from urllib.parse import unquote

import pytest

import export
import server
import video
from conftest import BASE
from test_api import start, wait_status


def get_raw(path):
    try:
        with urllib.request.urlopen(BASE + path, timeout=30) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def make_clip(path, sec=3):
    subprocess.run([server.FFMPEG, "-v", "error", "-y",
                    "-f", "lavfi", "-i", f"testsrc=size=160x120:rate=10:duration={sec}",
                    "-f", "lavfi", "-i", f"sine=frequency=440:duration={sec}",
                    "-c:v", "mpeg4", "-c:a", "aac", "-shortest", str(path)], check=True)
    return path


def streams(path):
    r = subprocess.run([server.FFMPEG, "-hide_banner", "-i", str(path)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return r.stderr


# ---------------------------------------------------------------- SRT

def test_srt_format():
    srt = export.make_srt([{"start": 1.5, "end": 3.25, "text": " Zdravo  svima "},
                           {"start": 3661.0, "end": 3661.0, "text": "kasnije"},
                           {"start": 5, "end": 6, "text": "  "}])
    assert srt == ("1\n00:00:01,500 --> 00:00:03,250\nZdravo svima\n\n"
                   "2\n01:01:01,000 --> 01:01:01,500\nkasnije\n")


def test_srt_endpoint_script_choice(api):
    jid = start(api, "Vid00000s01", duration=10)
    wait_status(api, jid, "done")
    code, h, lat = get_raw(f"/jobs/{jid}/srt?script=latin")
    assert code == 200 and h["Content-Type"].startswith("application/x-subrip")
    assert unquote(h["Content-Disposition"]).endswith("Видео Vid00000s01.srt")
    assert "Zdravo" in lat.decode() and "00:00:00,000 -->" in lat.decode()
    cyr = get_raw(f"/jobs/{jid}/srt?script=cyrillic")[2].decode()
    assert "Здраво" in cyr and "Zdravo" not in cyr


def test_srt_errors(api):
    assert get_raw("/jobs/youtube-nope/srt")[0] == 404


# ---------------------------------------------------------------- MP4

def test_mux_adds_named_subtitle_tracks(tmp_path):
    src = make_clip(tmp_path / "in.mp4")
    subs = []
    for script, _ in video.TRACKS:
        f = tmp_path / f"{script}.srt"
        f.write_text(export.make_srt([{"start": 0.5, "end": 2, "text": "Здраво" if script == "cyrillic" else "Zdravo"}]),
                     "utf-8")
        subs.append(f)
    ex = video.Exports(ffmpeg=server.FFMPEG, ydl_opts=server.ydl_opts, transcript=None, work_dir=tmp_path)
    ex.mux(src, subs, tmp_path / "out.mp4")
    info = streams(tmp_path / "out.mp4")
    assert info.count("Subtitle: mov_text") == 2
    assert "Latinica" in info and "Ћирилица" in info and "(srp)" in info
    cyr = subprocess.run([server.FFMPEG, "-v", "error", "-i", str(tmp_path / "out.mp4"), "-map", "0:s:1",
                          "-f", "srt", "-"], capture_output=True, text=True, encoding="utf-8").stdout
    assert "Здраво" in cyr


@pytest.fixture
def mp4_exports(tmp_path, monkeypatch):
    calls = []

    def fake_download(url, folder, on_progress):
        calls.append(url)
        on_progress(0.5)
        return make_clip(folder / "video.mp4")

    ex = video.Exports(ffmpeg=server.FFMPEG, ydl_opts=server.ydl_opts, transcript=server.transcript_for,
                       work_dir=tmp_path / "work", out_dir=tmp_path / "Downloads", download=fake_download)
    monkeypatch.setattr(server, "_exports", ex)
    revealed = []
    monkeypatch.setattr(video, "reveal", revealed.append)
    ex.calls, ex.revealed, ex.out = calls, revealed, tmp_path / "Downloads"
    return ex


def test_mp4_export_flow(api, mp4_exports):
    jid = start(api, "Vid00000m01", duration=10)
    wait_status(api, jid, "done")
    code, st = api.post(f"/jobs/{jid}/mp4")
    assert code == 200 and st["state"] in ("downloading", "muxing", "done")
    api.wait_for(lambda: api.get("/exports")[1].get(jid, {}).get("state") == "done", 30, what="MP4 готов")
    st = api.get("/exports")[1][jid]
    out = mp4_exports.out / "Видео Vid00000m01.mp4"
    assert st["file"] == str(out) and out.exists() and st["size"] == out.stat().st_size
    assert streams(out).count("Subtitle: mov_text") == 2
    # SRT рядом: Медиаплеер Windows дорожки внутри MP4 не показывает, а такой файл подхватывает
    lat, cyr = out.with_suffix(".srt"), out.with_name(out.stem + ".sr-Cyrl.srt")
    assert st["srt"] == [str(lat), str(cyr)]
    assert lat.read_bytes().startswith(b"\xef\xbb\xbf")  # BOM: плееры Windows узнают UTF-8
    assert "Zdravo" in lat.read_text("utf-8-sig") and "Здраво" in cyr.read_text("utf-8-sig")
    assert not list((mp4_exports.work).glob("video-*"))  # временная папка убрана
    assert mp4_exports.calls == ["https://www.youtube.com/watch?v=Vid00000m01"]

    assert api.post(f"/exports/{jid}/reveal")[0] == 200
    assert mp4_exports.revealed == [str(out)]

    # второй раз — новый файл рядом, старый не затирается
    api.post(f"/jobs/{jid}/mp4")
    api.wait_for(lambda: api.get("/exports")[1][jid]["file"] != str(out)
                 and api.get("/exports")[1][jid]["state"] == "done", 30, what="второй MP4")
    assert (mp4_exports.out / "Видео Vid00000m01 (2).mp4").exists() and out.exists()


def test_mp4_download_error_is_reported(api, mp4_exports):
    def broken(url, folder, on_progress):
        raise RuntimeError("видео недоступно")
    mp4_exports.download_video = broken
    jid = start(api, "Vid00000m02", duration=10)
    wait_status(api, jid, "done")
    api.post(f"/jobs/{jid}/mp4")
    api.wait_for(lambda: api.get("/exports")[1].get(jid, {}).get("state") == "error", 10, what="ошибка MP4")
    assert "недоступно" in api.get("/exports")[1][jid]["error"]


def test_mp4_errors(api, mp4_exports):
    assert api.post("/jobs/youtube-nope/mp4")[0] == 404
    jid = "youtube-emptymp401"
    (server.CACHE / f"{jid}.json").write_text(json.dumps({
        "url": "https://www.youtube.com/watch?v=emptymp401", "title": "Prazno", "duration": 60,
        "complete": False, "covered": [], "segments": []}), "utf-8")
    assert api.post(f"/jobs/{jid}/mp4")[0] == 409
    assert api.post("/exports/youtube-nope/reveal")[0] == 404


def test_default_folder_is_videos_srpski_titlovi():
    d = video.out_dir_default()
    assert d.name == "Srpski titlovi"
    assert d.parent == video.videos_dir()


@pytest.mark.skipif(__import__("sys").platform != "win32", reason="Проводник — только Windows")
def test_reveal_quotes_only_the_path(monkeypatch, tmp_path):
    """Регресс: путь с пробелами в «/select,…» целиком в кавычках — Проводник открывал «Документы»."""
    got = []
    monkeypatch.setattr(video.subprocess, "Popen", lambda cmd, **kw: got.append(cmd))
    f = tmp_path / "Ivana Živojinović Kako sam.mp4"
    video.reveal(f)
    assert got == [f'explorer /select,"{f}"']


def test_mkv_export_has_titled_tracks_and_no_side_srt(api, mp4_exports):
    """MKV — для Медиаплеера Windows: встроенные дорожки он видит только в MKV."""
    jid = start(api, "Vid00000k01", duration=10)
    wait_status(api, jid, "done")
    code, st = api.post(f"/jobs/{jid}/video", {"format": "mkv"})
    assert code == 200 and st["format"] == "mkv"
    api.wait_for(lambda: api.get("/exports")[1].get(jid, {}).get("state") == "done", 30, what="MKV готов")
    st = api.get("/exports")[1][jid]
    out = mp4_exports.out / "Видео Vid00000k01.mkv"
    assert st["file"] == str(out) and st["format"] == "mkv" and st["srt"] == []
    info = streams(out)
    assert info.count("Subtitle: subrip") == 2 and "Latinica" in info and "Ћирилица" in info
    assert not list(mp4_exports.out.glob("*.srt"))  # те же субтитры второй раз плееру не нужны


def test_unknown_format_falls_back_to_default(api, mp4_exports):
    jid = start(api, "Vid00000k02", duration=10)
    wait_status(api, jid, "done")
    assert api.post(f"/jobs/{jid}/video", {"format": "avi"})[1]["format"] == video.DEFAULT_FORMAT
    api.wait_for(lambda: api.get("/exports")[1][jid]["state"] == "done", 30)
