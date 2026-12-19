"""Общая обвязка тестов сервера.

Сервер запускается один раз на всю сессию, во временной папке данных и на свободном порту.
Сеть (yt-dlp), скачивание и Whisper подменены быстрыми подделками, поэтому тесты идут
за секунды, без GPU и интернета, но через настоящий HTTP и настоящий фоновый worker.
"""

import json
import os
import socket
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# до импорта server: он читает их при загрузке модуля
DATA = Path(tempfile.mkdtemp(prefix="srpski-test-"))
os.environ["SUBS_DATA"] = str(DATA)
os.environ["SUBS_PORT"] = os.environ.get("SUBS_TEST_PORT") or str(_free_port())  # e2e задаёт 8765
os.environ.setdefault("WHISPER_ENGINE", "cpu")  # не трогаем CUDA при импорте
os.environ["SRPSKI_LANG"] = "ru"  # тексты ошибок в тестах — русские, независимо от системы
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402

import server  # noqa: E402

SR = server.SR


# ---------------------------------------------------------------- подделки

class FakeVideos:
    """Каталог «видео»: id -> длительность. Аудио — тишина нужной длины."""

    def __init__(self):
        self.durations = {}
        self.titles = {}
        self.download_delay = 0.0
        self.downloads = []

    def add(self, vid, duration=30.0, title=None):
        self.durations[vid] = duration
        self.titles[vid] = title or f"Видео {vid}"
        return f"https://www.youtube.com/watch?v={vid}"

    def job_id_for(self, url):
        vid = server.youtube_id(url)
        if vid not in self.durations:
            raise ValueError("По этому адресу не отдельное видео (канал или плейлист). Откройте само видео.")
        info = {"id": vid, "extractor_key": "Youtube", "title": self.titles[vid],
                "duration": self.durations[vid]}
        return f"youtube-{vid.lower()}", info

    def download(self, job):
        if server.local_path(job.url):
            return _real_download(job)  # видео с компьютера — настоящее чтение файла через ffmpeg
        job.status = "downloading"
        job.updated = time.time()
        vid = server.youtube_id(job.url)
        self.downloads.append(vid)
        # имя аудио — в исходном регистре id, как у yt-dlp
        path = server.CACHE / f"youtube-{vid}.webm"
        path.write_bytes(b"fake audio")
        deadline = time.time() + self.download_delay
        while time.time() < deadline and not job.deleted:
            time.sleep(0.01)
        dur = self.durations[vid]
        job.duration = dur
        return str(path), np.zeros(int(dur * SR), dtype=np.float32)


class FakeModel:
    """Whisper: по сегменту на каждые 5 с куска, текст — время начала (кириллицей и латиницей)."""

    def __init__(self):
        self.delay = 0.0     # пауза на каждый сегмент — чтобы успеть прервать
        self.calls = 0

    def transcribe(self, audio, language):
        self.calls += 1
        length = len(audio) / SR
        t = 0.0
        while t < length - 0.01:
            if self.delay:
                time.sleep(self.delay)
            end = min(t + 5.0, length)
            yield SimpleNamespace(start=t, end=end, text=f" Здраво {int(t)} ljudi", words=None,
                                  no_speech_prob=0.0, avg_logprob=-0.1)
            t = end


_real_download = server.download
videos = FakeVideos()
model = FakeModel()
server.job_id_for = videos.job_id_for
server.download = videos.download
server.get_model = lambda: model
server.on_shutdown = lambda: None

# сколько задач worker выполняет прямо сейчас — тест ждёт нуля, прежде чем чистить
running = {"n": 0}
_real_run_job = server.run_job


def _counted_run_job(job):
    running["n"] += 1
    try:
        return _real_run_job(job)
    finally:
        running["n"] -= 1


server.run_job = _counted_run_job

_httpd = server.start(preload=False)
BASE = f"http://127.0.0.1:{server.PORT}"


# ---------------------------------------------------------------- HTTP-клиент

def request(method, path, body=None, content_type="application/json"):
    data = None if body is None else json.dumps(body).encode()
    if method == "POST" and data is None:
        data = b"{}"
    req = urllib.request.Request(BASE + path, data=data, method=method)
    if method == "POST" and content_type:
        req.add_header("Content-Type", content_type)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def get(path):
    return request("GET", path)


def post(path, body=None, **kw):
    return request("POST", path, body, **kw)


def wait_for(cond, timeout=10.0, what="условие"):
    deadline = time.time() + timeout
    while time.time() < deadline:
        v = cond()
        if v:
            return v
        time.sleep(0.02)
    raise AssertionError(f"не дождались: {what}")


def job_status(jid):
    return get(f"/jobs/{jid}")[1].get("status")


# ---------------------------------------------------------------- изоляция тестов

def _idle():
    return running["n"] == 0


@pytest.fixture(autouse=True)
def clean_state():
    """Каждый тест — с пустой очередью, пустым кэшем и снятой паузой."""
    yield
    with server.jobs_lock:
        for j in server.jobs.values():
            j.stop_requested = True
            j.deleted = True
            if j.status in ("queued", "paused"):
                j.status = "deleted"  # чтобы worker не взял её между тестами
    model.delay = 0.0
    videos.download_delay = 0.0
    server.set_paused_all(False)
    wait_for(_idle, what="worker освободился")
    with server.jobs_lock:
        server.jobs.clear()
    server.deleted_ids.clear()
    server._disk_meta.clear()
    server.current_job = None
    for f in server.CACHE.iterdir():
        f.unlink()
    server.CRASHES.unlink(missing_ok=True)
    server.RUNNING_MARK.unlink(missing_ok=True)
    videos.durations.clear()
    videos.downloads.clear()


@pytest.fixture
def api():
    return SimpleNamespace(get=get, post=post, request=request, wait_for=wait_for,
                           status=job_status, videos=videos, model=model, server=server)
