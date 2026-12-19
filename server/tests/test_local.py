"""Видео с компьютера: распознавание без скачивания, файл пользователя не трогаем, MP4 рядом."""

import subprocess

import pytest

import server
import video
from test_video import make_clip, mp4_exports, streams  # noqa: F401  (фикстура)


@pytest.fixture
def clip(tmp_path):
    folder = tmp_path / "Moji video"
    folder.mkdir()
    return make_clip(folder / "Moj film.mp4", sec=12)


def submit(api, path):
    code, data = api.post("/jobs", {"url": path.resolve().as_uri(), "start": 0, "background": True})
    assert code == 200, data
    return data["id"]


def test_local_video_recognized_and_kept(api, clip):
    jid = submit(api, clip)
    assert jid.startswith("local-")
    api.wait_for(lambda: api.status(jid) == "done", 20, what="распознано")
    code, data = api.get(f"/jobs/{jid}")
    assert data["title"] == "Moj film" and data["total"] >= 2
    assert abs(data["duration"] - 12) < 0.5
    assert clip.exists()                   # своё видео пользователя не удаляем
    assert api.videos.downloads == []      # ничего не качали


def test_same_file_same_job(api, clip):
    a = submit(api, clip)
    api.wait_for(lambda: api.status(a) == "done", 20)
    assert submit(api, clip) == a
    assert server.local_job_id(clip) == a


def test_missing_file(api, tmp_path):
    code, data = api.post("/jobs", {"url": (tmp_path / "nema.mp4").as_uri(), "background": True})
    assert code == 400 and "файла нет" in data["error"]


def test_local_resumes_after_restart(api, clip):
    """После перезапуска — на паузе, «Продолжить» (тот же POST /jobs) доделывает."""
    api.model.delay = 0.05
    jid = submit(api, clip)
    api.wait_for(lambda: server.jobs[jid].segments, 20, what="первые строки")
    server.stop_job(server.jobs[jid])
    api.wait_for(lambda: api.status(jid) == "stopped", 20)
    api.model.delay = 0.0
    assert submit(api, clip) == jid
    api.wait_for(lambda: api.status(jid) == "done", 20)
    assert clip.exists()


def test_mp4_of_local_video_goes_next_to_it(api, clip, mp4_exports):
    jid = submit(api, clip)
    api.wait_for(lambda: api.status(jid) == "done", 20)
    api.post(f"/jobs/{jid}/mp4")
    api.wait_for(lambda: api.get("/exports")[1].get(jid, {}).get("state") in ("done", "error"), 30)
    st = api.get("/exports")[1][jid]
    assert st["state"] == "done", st
    out = clip.with_name("Moj film (titlovi).mp4")
    assert st["file"] == str(out) and out.exists()
    assert streams(out).count("Subtitle: mov_text") == 2
    assert mp4_exports.calls == []  # не качали


def test_mkv_fallback_when_codecs_do_not_fit_mp4(api, tmp_path, mp4_exports):
    """MKV с кодеком, которого нет в MP4 (huffyuv), — получаем MKV с дорожками SRT."""
    src = tmp_path / "stari.mkv"
    subprocess.run([server.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=8",
                    "-f", "lavfi", "-i", "sine=duration=8", "-c:v", "huffyuv", "-c:a", "pcm_s16le", str(src)], check=True)
    jid = submit(api, src)
    api.wait_for(lambda: api.status(jid) == "done", 20)
    api.post(f"/jobs/{jid}/mp4")
    api.wait_for(lambda: api.get("/exports")[1].get(jid, {}).get("state") in ("done", "error"), 30)
    st = api.get("/exports")[1][jid]
    assert st["state"] == "done", st
    assert st["file"].endswith("stari (titlovi).mkv")
    assert streams(st["file"]).count("Subtitle: subrip") == 2


def test_picker_cancel_and_pick(api, clip, monkeypatch):
    monkeypatch.setattr(video, "pick_file", lambda title: None)
    assert api.post("/local/pick")[1] == {"cancelled": True}
    monkeypatch.setattr(video, "pick_file", lambda title: str(clip))
    code, data = api.post("/local/pick")
    assert code == 200 and data["id"].startswith("local-") and data["title"] == "Moj film"
    api.wait_for(lambda: api.status(data["id"]) == "done", 20)


def test_picker_busy(api, monkeypatch):
    def busy(title):
        raise video.PickerBusy()
    monkeypatch.setattr(video, "pick_file", busy)
    code, data = api.post("/local/pick")
    assert code == 409 and "уже открыто" in data["error"]
