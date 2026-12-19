"""Вылеты: журнал с временем, поток распознавания живуч, видео-«убийца» не роняет сервер по кругу."""

import io
import json
import re
import threading

import logs
import server
from test_api import start, wait_status


# ---------------------------------------------------------------- журнал

def test_log_lines_get_timestamps():
    buf = io.StringIO()
    out = logs._Stamped(buf)
    out.write("первая\nвто")
    out.write("рая\n")
    lines = buf.getvalue().splitlines()
    assert len(lines) == 2
    assert all(re.match(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d ", ln) for ln in lines)
    assert lines[0].endswith("первая") and lines[1].endswith("вторая")


def test_log_keeps_only_last_progress_frame():
    """Прогресс с \\r (yt-dlp, tqdm) не превращается в километровую строку."""
    buf = io.StringIO()
    out = logs._Stamped(buf)
    out.write("[download]  10%\r[download]  50%\r[download] 100%\n")
    assert buf.getvalue().count("[download]") == 1
    assert "100%" in buf.getvalue()


def test_log_rotates_when_big(tmp_path, monkeypatch):
    monkeypatch.setattr(logs, "LOG_MAX", 10)
    log = tmp_path / "server.log"
    log.write_text("x" * 100, "utf-8")
    logs._rotate(log)
    assert not log.exists() and (tmp_path / "server.log.1").read_text("utf-8") == "x" * 100


def test_error_writes_traceback(capsys):
    try:
        1 / 0
    except ZeroDivisionError as e:
        logs.error("проверка", e)
    out = capsys.readouterr().out
    assert "[error] проверка" in out and "ZeroDivisionError" in out and "Traceback" in out


# ---------------------------------------------------------------- поток распознавания

def test_worker_survives_error_outside_job(api, monkeypatch):
    """Ошибка при выборе задачи не должна молча остановить всё распознавание."""
    calls = {"n": 0}
    real = server.Job.watched

    def flaky(self):
        if threading.current_thread().name != "worker":
            return real(self)
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("сбой при выборе задачи")
        return real(self)

    monkeypatch.setattr(server.Job, "watched", flaky)
    jid = start(api, "Vid00000c01", duration=10)
    wait_status(api, jid, "done")
    assert calls["n"] > 1


def test_running_mark_cleared_after_job(api):
    jid = start(api, "Vid00000c02", duration=10)
    wait_status(api, jid, "done")
    api.wait_for(lambda: not server.RUNNING_MARK.exists(), what="метка снята")


# ---------------------------------------------------------------- видео, на котором падали

def _crashed_on(jid, times):
    for _ in range(times):
        server.RUNNING_MARK.write_text(json.dumps({"id": jid}), "utf-8")
        server.note_crash(after_crash=True)


def test_crash_counted_only_after_crash():
    """Выключили компьютер посреди распознавания — это не вылет."""
    server.RUNNING_MARK.write_text(json.dumps({"id": "youtube-x"}), "utf-8")
    server.note_crash(after_crash=False)
    assert server.crash_counts() == {} and not server.RUNNING_MARK.exists()

    _crashed_on("youtube-x", 1)
    assert server.crash_counts() == {"youtube-x": 1} and not server.RUNNING_MARK.exists()


def test_video_that_crashed_twice_gets_error_not_another_crash(api):
    jid = server.job_id_for(api.videos.add("Vid00000c03", 10))[0]
    _crashed_on(jid, server.CRASH_LIMIT)
    start(api, "Vid00000c03", duration=10)
    wait_status(api, jid, "error")
    code, data = api.get(f"/jobs/{jid}")
    assert "падала" in data["error"]
    assert not server.RUNNING_MARK.exists()


def test_one_crash_still_retries(api):
    jid = server.job_id_for(api.videos.add("Vid00000c04", 10))[0]
    _crashed_on(jid, server.CRASH_LIMIT - 1)
    start(api, "Vid00000c04", duration=10)
    wait_status(api, jid, "done")
    assert jid not in server.crash_counts()  # распознали — счётчик забыт


def test_delete_gives_crashed_video_a_new_chance(api):
    jid = server.job_id_for(api.videos.add("Vid00000c05", 10))[0]
    _crashed_on(jid, server.CRASH_LIMIT)
    start(api, "Vid00000c05", duration=10)
    wait_status(api, jid, "error")
    assert api.post(f"/jobs/{jid}/delete")[0] == 200
    assert jid not in server.crash_counts()
    start(api, "Vid00000c05", duration=10)
    wait_status(api, jid, "done")


# ---------------------------------------------------------------- HTTP

def test_handler_error_is_logged_and_answered(api, monkeypatch, capsys):
    def boom(*a, **kw):
        raise RuntimeError("сломалось")
    monkeypatch.setattr(server, "list_jobs", boom)
    code, data = api.get("/jobs")
    assert code == 500 and "сломалось" in data["error"]
    code, _ = api.get("/health")  # сервер жив
    assert code == 200
