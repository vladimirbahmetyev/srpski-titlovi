"""Локальный сервер субтитров: yt-dlp скачивает аудио, faster-whisper распознаёт.

API (только 127.0.0.1):
  GET  /health
  POST /jobs            {"url": "...", "start": 123.4}  -> {"id", "status", ...}
  POST /jobs/<id>/focus  {"start": 123.4}  -> сменить приоритет после перемотки
  GET  /jobs/<id>?from=0&script=latin|cyrillic|original
"""

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HOST = "127.0.0.1"
PORT = int(os.environ.get("SUBS_PORT", "8765"))
MODEL_NAME = os.environ.get("WHISPER_MODEL", "large-v3")
LANGUAGE = os.environ.get("WHISPER_LANG", "sr")
CACHE = Path(__file__).parent / "cache"
CHUNK = 90.0      # секунд аудио за один проход: после перемотки переключаемся быстро
TAIL = 2.0        # хвост куска отбрасываем, чтобы не резать фразы на стыке
SR = 16000

CACHE.mkdir(exist_ok=True)


def add_cuda_dll_dirs():
    """cuBLAS / cuDNN из pip-пакетов nvidia-* делаем видимыми для ctranslate2 на Windows."""
    if sys.platform != "win32":
        return
    try:
        import nvidia  # namespace package
    except ImportError:
        return
    for base in nvidia.__path__:
        for sub in Path(base).iterdir():
            bin_dir = sub / "bin"
            if bin_dir.is_dir():
                os.add_dll_directory(str(bin_dir))
                os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ["PATH"]


add_cuda_dll_dirs()

import yt_dlp  # noqa: E402
import numpy as np  # noqa: E402
from faster_whisper import WhisperModel  # noqa: E402

FFMPEG = shutil.which("ffmpeg")
if not FFMPEG:
    sys.exit("Нужен ffmpeg в PATH: https://www.gyan.dev/ffmpeg/builds/")


def decode_audio(path, sampling_rate=16000):
    """Любой файл -> моно float32 через ffmpeg."""
    out = subprocess.run(
        [FFMPEG, "-nostdin", "-v", "error", "-i", str(path),
         "-ac", "1", "-ar", str(sampling_rate), "-f", "f32le", "-"],
        capture_output=True, check=True,
    ).stdout
    return np.frombuffer(out, dtype=np.float32)

# ---------------------------------------------------------------- транслитерация

CYR2LAT = {
    "А": "A", "Б": "B", "В": "V", "Г": "G", "Д": "D", "Ђ": "Đ", "Е": "E", "Ж": "Ž",
    "З": "Z", "И": "I", "Ј": "J", "К": "K", "Л": "L", "Љ": "Lj", "М": "M", "Н": "N",
    "Њ": "Nj", "О": "O", "П": "P", "Р": "R", "С": "S", "Т": "T", "Ћ": "Ć", "У": "U",
    "Ф": "F", "Х": "H", "Ц": "C", "Ч": "Č", "Џ": "Dž", "Ш": "Š",
}
CYR2LAT.update({k.lower(): v.lower() for k, v in CYR2LAT.items()})

LAT2CYR = {v: k for k, v in CYR2LAT.items()}
LAT2CYR.update({"LJ": "Љ", "NJ": "Њ", "DŽ": "Џ"})
_lat_re = re.compile("|".join(sorted(map(re.escape, LAT2CYR), key=len, reverse=True)))


def to_script(text, script):
    if script == "latin":
        return "".join(CYR2LAT.get(c, c) for c in text)
    if script == "cyrillic":
        return _lat_re.sub(lambda m: LAT2CYR[m.group(0)], text)
    return text


# ---------------------------------------------------------------- модель

_model = None
_model_lock = threading.Lock()


def get_model():
    global _model
    with _model_lock:
        if _model is None:
            try:
                _model = WhisperModel(MODEL_NAME, device="cuda", compute_type="float16")
                print(f"[model] {MODEL_NAME} на GPU", flush=True)
            except Exception as e:  # нет CUDA — работаем на CPU, медленно
                print(f"[model] GPU недоступен ({e}), перехожу на CPU", flush=True)
                _model = WhisperModel(MODEL_NAME, device="cpu", compute_type="int8")
        return _model


# ---------------------------------------------------------------- задачи


class Job:
    def __init__(self, job_id, url, start):
        self.id = job_id
        self.url = url
        self.focus = max(0.0, float(start or 0))
        self.status = "queued"
        self.error = None
        self.title = None
        self.duration = None
        self.segments = []      # в порядке появления
        self.covered = []       # [[a, b], ...] уже распознанные интервалы
        self.lock = threading.Lock()

    # --- покрытие
    def covered_until(self, t):
        """Если t внутри покрытого интервала, вернуть его конец, иначе None."""
        for a, b in self.covered:
            if a <= t < b:
                return b
        return None

    def next_covered_start(self, t):
        starts = [a for a, _ in self.covered if a > t]
        return min(starts) if starts else self.duration

    def mark(self, a, b):
        iv = sorted(self.covered + [[a, b]])
        merged = []
        for x, y in iv:
            if merged and x <= merged[-1][1] + 0.01:
                merged[-1][1] = max(merged[-1][1], y)
            else:
                merged.append([x, y])
        self.covered = merged

    def next_point(self):
        """Первая нераспознанная точка начиная с focus, потом с начала."""
        for origin in (self.focus, 0.0):
            t = origin
            while t < self.duration - 0.5:
                end = self.covered_until(t)
                if end is None:
                    return t
                t = end
        return None

    def progress(self):
        if not self.duration:
            return 0.0
        return min(1.0, sum(b - a for a, b in self.covered) / self.duration)

    def to_json(self, frm=0, script="latin"):
        with self.lock:
            segs = [
                {"start": s["start"], "end": s["end"], "text": to_script(s["text"], script)}
                for s in self.segments[frm:]
            ]
            return {
                "id": self.id,
                "status": self.status,
                "error": self.error,
                "title": self.title,
                "duration": self.duration,
                "progress": round(self.progress(), 4),
                "total": len(self.segments),
                "segments": segs,
            }


jobs = {}
jobs_lock = threading.Lock()
work_cv = threading.Condition()


def ydl_opts(**extra):
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "format": "bestaudio/best",
        "outtmpl": str(CACHE / "%(extractor)s-%(id)s.%(ext)s"),
        "js_runtimes": {"node": {}},
    }
    opts.update(extra)
    return opts


def job_id_for(url):
    with yt_dlp.YoutubeDL(ydl_opts()) as ydl:
        info = ydl.extract_info(url, download=False)
    if info.get("is_live"):
        raise ValueError("Прямые трансляции не поддерживаются")
    jid = re.sub(r"[^\w.-]", "_", f"{info['extractor_key']}-{info['id']}".lower())
    return jid, info


def transcript_path(jid):
    return CACHE / f"{jid}.json"


def submit(url, start):
    jid, info = job_id_for(url)
    with jobs_lock:
        job = jobs.get(jid)
        if job and job.status == "error":
            job = None  # повторная попытка после ошибки
        if job:
            job.focus = max(0.0, float(start or 0))  # перемотка: сменить приоритет
        else:
            job = Job(jid, url, start)
            job.title = info.get("title")
            job.duration = info.get("duration")
            saved = transcript_path(jid)
            if saved.exists():
                data = json.loads(saved.read_text("utf-8"))
                job.segments = data["segments"]
                job.duration = data["duration"]
                job.covered = [[0.0, job.duration]]
                job.status = "done"
            else:
                job._info = info
            jobs[jid] = job
    with work_cv:
        work_cv.notify_all()
    return job


def download(job):
    job.status = "downloading"
    with yt_dlp.YoutubeDL(ydl_opts()) as ydl:
        info = ydl.process_ie_result(job._info, download=True)
    path = info["requested_downloads"][0]["filepath"]
    audio = decode_audio(path, sampling_rate=SR)
    job.duration = len(audio) / SR
    return path, audio


MAX_CUE_SEC = 6.0
MAX_CUE_CHARS = 80


def split_cues(seg, offset):
    """Длинный сегмент Whisper -> короткие субтитры по словам."""
    words = seg.words or []
    if not words:
        return [{"start": round(offset + seg.start, 2), "end": round(offset + seg.end, 2),
                 "text": seg.text.strip()}]
    cues, cur = [], []

    def flush():
        if cur:
            text = "".join(w.word for w in cur).strip()
            if text:
                cues.append({"start": round(offset + cur[0].start, 2),
                             "end": round(offset + cur[-1].end, 2), "text": text})
            cur.clear()

    for w in words:
        if cur:
            text = "".join(x.word for x in cur)
            dur = w.end - cur[0].start
            gap = w.start - cur[-1].end
            sentence_end = text.rstrip().endswith((".", "?", "!", "…"))
            comma = text.rstrip().endswith((",", ";", ":"))
            if (dur > MAX_CUE_SEC or len(text) + len(w.word) > MAX_CUE_CHARS or gap > 0.8
                    or (sentence_end and len(text) > 20)
                    or (comma and len(text) > 45)):
                flush()
        cur.append(w)
    flush()
    return cues


def run_job(job):
    path, audio = download(job)
    job.status = "transcribing"
    model = get_model()
    while True:
        with job.lock:
            p = job.next_point()
        if p is None:
            break
        limit = job.next_covered_start(p)
        end = min(p + CHUNK, limit)
        is_edge = end >= limit  # дальше уже распознано или конец файла
        piece = audio[int(p * SR): int(end * SR)]
        segments, _ = model.transcribe(
            piece,
            language=LANGUAGE,
            beam_size=5,
            vad_filter=True,
            condition_on_previous_text=False,
            word_timestamps=True,
        )
        done_to = p
        for s in segments:
            a, b = p + s.start, p + s.end
            if not is_edge and b > end - TAIL:
                break
            if s.text.strip() and not (s.no_speech_prob > 0.6 and s.avg_logprob < -1.0):
                cues = split_cues(s, p)
                with job.lock:
                    job.segments.extend(cues)
            done_to = b
        if is_edge:
            done_to = end
        else:
            done_to = max(done_to, end - TAIL) if done_to <= p else done_to
        with job.lock:
            job.mark(p, max(done_to, p + 0.5))
    with job.lock:
        job.segments.sort(key=lambda s: s["start"])
        job.status = "done"
        transcript_path(job.id).write_text(
            json.dumps({"url": job.url, "title": job.title, "duration": job.duration,
                        "segments": job.segments}, ensure_ascii=False),
            "utf-8",
        )
    try:
        os.remove(path)
    except OSError:
        pass


def worker():
    while True:
        with work_cv:
            job = None
            while job is None:
                pending = [j for j in jobs.values() if j.status == "queued"]
                if pending:
                    job = pending[-1]  # последнее открытое видео — первым
                else:
                    work_cv.wait()
        t0 = time.time()
        print(f"[job] {job.id}: {job.title}", flush=True)
        try:
            run_job(job)
            print(f"[job] {job.id} готово за {time.time() - t0:.0f} с", flush=True)
        except Exception as e:
            traceback.print_exc()
            job.status = "error"
            job.error = str(e)


# ---------------------------------------------------------------- HTTP


class Handler(BaseHTTPRequestHandler):
    def send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path == "/health":
            return self.send(200, {"ok": True, "model": MODEL_NAME, "language": LANGUAGE})
        m = re.fullmatch(r"/jobs/([\w.-]+)", u.path)
        if m:
            job = jobs.get(m.group(1))
            if not job:
                return self.send(404, {"error": "нет такой задачи"})
            frm = int(q.get("from", ["0"])[0])
            script = q.get("script", ["latin"])[0]
            return self.send(200, job.to_json(frm, script))
        self.send(404, {"error": "not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        m = re.fullmatch(r"/jobs/([\w.-]+)/focus", path)
        if m:
            job = jobs.get(m.group(1))
            if not job:
                return self.send(404, {"error": "нет такой задачи"})
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            job.focus = max(0.0, float(data.get("start", 0)))
            return self.send(200, {"ok": True})
        if path != "/jobs":
            return self.send(404, {"error": "not found"})
        try:
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            job = submit(data["url"], data.get("start", 0))
            self.send(200, job.to_json(frm=10**9))
        except Exception as e:
            self.send(400, {"error": str(e)})

    def log_message(self, *args):
        pass


def main():
    threading.Thread(target=worker, daemon=True).start()
    if "--preload" in sys.argv:
        threading.Thread(target=get_model, daemon=True).start()
    print(f"Сервер субтитров: http://{HOST}:{PORT}  (модель {MODEL_NAME}, язык {LANGUAGE})", flush=True)
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
