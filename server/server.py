"""Локальный сервер субтитров: yt-dlp скачивает аудио, faster-whisper распознаёт.

API (только 127.0.0.1):
  GET  /health
  GET  /jobs            -> список видео: активные и готовые из кэша
  POST /jobs            {"url": "...", "start": 123.4}  -> {"id", "status", ...}
  POST /jobs/<id>/focus  {"start": 123.4}  -> сменить приоритет после перемотки
  POST /jobs/<id>/stop   -> остановить (прогресс сохраняется; POST /jobs продолжит)
  POST /jobs/<id>/detach -> вкладку с видео закрыли: пауза, если никто больше не смотрит
  POST /jobs/<id>/delete -> удалить полностью (остановить, стереть субтитры и аудио)
  POST /jobs/<id>/redo   {"start": 123.4} -> распознать заново (стереть субтитры; сначала — с этого места)
  POST /pause_all       {"paused": true|false}  -> общая пауза / продолжить всё
  POST /shutdown        -> выключиться (установщик при обновлении)
  Все POST — только с Content-Type: application/json.
  GET  /jobs/<id>?from=0&script=latin|cyrillic|original
"""

import hashlib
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
from types import SimpleNamespace
from urllib.parse import parse_qs, quote, urlparse
from urllib.request import url2pathname

import logs

HOST = "127.0.0.1"
PORT = int(os.environ.get("SUBS_PORT", "8765"))
LANGUAGE = os.environ.get("WHISPER_LANG", "sr")
CHUNK = 90.0      # секунд аудио за один проход: после перемотки переключаемся быстро
TAIL = 2.0        # хвост куска отбрасываем, чтобы не резать фразы на стыке
MAX_WORD_SEC = 4.0  # слово дольше — Whisper «проглотил» речь: распознаём оттуда заново
GAP_SEC = 8.0     # пустота между репликами длиннее — распознаём её заново короткими кусками
GAP_PIECE = 15.0  # на коротких кусках Whisper не пропускает реплики, которые теряет на 90 с
# что Whisper «слышит» в тишине и музыке; при заполнении пустот такое отбрасываем
GAP_HALLUCINATIONS = {"hvala", "hvala vam", "hvala na pažnji", "hvala na gledanju",
                      "hvala što ste gledali", "pretplatite se", "titlovi", "prevod"}
SR = 16000
VIEWER_TIMEOUT = 180  # с: нет вестей от вкладки дольше — видео никто не смотрит (фоновые вкладки
                      # Chrome опрашивает раз в минуту, поэтому меньше нельзя)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # не мигать окнами консоли на Windows


def app_version():
    try:
        m = Path(__file__).resolve().parent.parent / "extension" / "manifest.json"
        return json.loads(m.read_text("utf-8"))["version"]
    except (OSError, ValueError, KeyError):
        return "0.0.0"


VERSION = app_version()
DATA = logs.data_dir()
CACHE = DATA / "cache"
CACHE.mkdir(parents=True, exist_ok=True)

import engines  # noqa: E402  (до numpy/ctranslate2: на Windows подключает DLL CUDA)
from i18n import t  # noqa: E402

ENGINE, MODEL_NAME, COMPUTE_TYPE, DEVICE_INFO = engines.detect()

import numpy as np  # noqa: E402
import yt_dlp  # noqa: E402


def _bin_near_python(name):
    """Исполняемый файл из того же окружения (пакеты deno/ffmpeg ставятся туда)."""
    for d in (Path(sys.executable).parent, Path(sys.executable).parent / "Scripts"):
        for n in (name, name + ".exe"):
            if (d / n).exists():
                return str(d / n)
    return shutil.which(name)


def find_ffmpeg():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return shutil.which("ffmpeg")


FFMPEG = find_ffmpeg()
if not FFMPEG:
    sys.exit(t("no_ffmpeg"))

# yt-dlp нужен JavaScript-движок для YouTube: deno из pip-пакета, иначе node
_deno = _bin_near_python("deno")
JS_RUNTIMES = {"deno": {"path": _deno}} if _deno else {"node": {}}


def decode_audio(path, sampling_rate=16000):
    """Любой файл -> моно float32 через ffmpeg."""
    out = subprocess.run(
        [FFMPEG, "-nostdin", "-v", "error", "-i", str(path),
         "-ac", "1", "-ar", str(sampling_rate), "-f", "f32le", "-"],
        capture_output=True, check=True, creationflags=NO_WINDOW,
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
model_state = {"state": "not_loaded", "error": None}  # not_loaded | loading | ready | error


def get_model():
    global _model
    with _model_lock:
        if _model is None:
            model_state.update(state="loading", error=None)
            print(f"[model] загружаю {MODEL_NAME} ({ENGINE}, {DEVICE_INFO})…", flush=True)
            try:
                _model = engines.create(ENGINE, MODEL_NAME, COMPUTE_TYPE)
            except Exception as e:
                model_state.update(state="error", error=str(e))
                raise
            model_state["state"] = "ready"
            print("[model] готова", flush=True)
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
        # только дописываем в конец: расширение забирает новые по номеру (?from=N),
        # поэтому порядок уже отданных строк менять нельзя (сортируем копию при выдаче на диск)
        self.segments = []
        # меняется, когда список строк собран заново (перезапуск сервера, задачу создали снова):
        # тогда номера ?from= у расширения устарели — оно перекачивает всё с начала
        self.epoch = f"{os.getpid()}-{time.time_ns()}"
        self.idle = threading.Event()   # снят, пока worker выполняет эту задачу
        self.idle.set()
        self.covered = []       # [[a, b], ...] уже распознанные интервалы
        self.updated = time.time()
        self.stop_requested = False
        self.deleted = False
        self.preempt = False             # пауза: пользователь выбрал другое видео
        self.requested = time.time()     # когда выбрали — чем позже, тем приоритетнее
        self.last_seen = time.time()     # последний опрос от вкладки с этим видео
        self.pinned = False              # «Продолжить» из popup: распознавать и без вкладки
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

    def watched(self):
        return self.pinned or time.time() - self.last_seen < VIEWER_TIMEOUT

    def summary(self):
        return {
            "watched": self.watched(),
            "reason": pause_reason(self),
            "id": self.id, "url": self.url, "title": self.title, "status": self.status,
            "error": self.error, "duration": self.duration,
            "progress": round(self.progress(), 4), "updated": self.updated,
        }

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
                "epoch": self.epoch,
                "reason": pause_reason(self),
                "segments": segs,
            }


jobs = {}
jobs_lock = threading.Lock()
work_cv = threading.Condition()


def ydl_opts(**extra):
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,  # прогресс скачивания в журнале — сотни строк мусора
        "noplaylist": True,
        "format": "bestaudio/best",
        "outtmpl": str(CACHE / "%(extractor)s-%(id)s.%(ext)s"),
        "js_runtimes": JS_RUNTIMES,
    }
    opts.update(extra)
    return opts


def job_id_for(url):
    # extract_flat: канал/плейлист не разбираем целиком (это минуты), а сразу отказываем
    with yt_dlp.YoutubeDL(ydl_opts(extract_flat=True)) as ydl:
        info = ydl.extract_info(url, download=False)
    if info.get("_type") in ("playlist", "multi_video", "url", "url_transparent"):
        raise ValueError(t("not_a_video"))
    if info.get("is_live"):
        raise ValueError(t("live"))
    jid = re.sub(r"[^\w.-]", "_", f"{info['extractor_key']}-{info['id']}".lower())
    return jid, info


def transcript_path(jid):
    return CACHE / f"{jid}.json"


def transcript_for(jid, script="latin"):
    """Субтитры видео целиком, по времени: из памяти (идёт распознавание) или с диска."""
    with jobs_lock:
        job = jobs.get(jid)
    if job is not None:
        with job.lock:
            data = {"id": jid, "title": job.title, "url": job.url, "duration": job.duration,
                    "complete": job.status == "done", "progress": job.progress(),
                    "segments": list(job.segments)}
    else:
        try:
            d = json.loads(transcript_path(jid).read_text("utf-8"))
        except (OSError, ValueError):
            return None
        cov = sum(b - a for a, b in d.get("covered", []))
        done = d.get("complete", True)
        data = {"id": jid, "title": d.get("title"), "url": d.get("url"), "duration": d.get("duration"),
                "complete": done, "progress": 1.0 if done else cov / (d.get("duration") or 1),
                "segments": d.get("segments", [])}
    data["segments"] = [{"start": x["start"], "end": x["end"], "text": to_script(x["text"], script)}
                        for x in sorted(data["segments"], key=lambda x: x["start"])]
    return data


def save_progress(job, complete=False):
    """Пишем на диск после каждого куска: перезапуск сервера не теряет работу."""
    if job.deleted:
        return
    with job.lock:
        data = {"url": job.url, "title": job.title, "duration": job.duration,
                "complete": complete, "stopped": job.status == "stopped", "covered": job.covered,
                "segments": sorted(job.segments, key=lambda x: x["start"])}
    path = transcript_path(job.id)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
    os.replace(tmp, path)  # атомарно: файл никогда не бывает недописанным


def load_saved(job):
    """Подхватить сохранённое. True — видео уже распознано полностью."""
    path = transcript_path(job.id)
    if not path.exists():
        return False
    try:
        data = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return False
    job.title = job.title or data.get("title")
    job.duration = data.get("duration") or job.duration
    job.segments = data.get("segments", [])
    complete = data.get("complete", True)  # старые файлы писались только готовыми
    job.covered = [[0.0, job.duration]] if complete else data.get("covered", [])
    if complete:
        job.status = "done"
    return complete


def youtube_id(url):
    """id видео YouTube из адреса без похода в сеть (watch?v=, youtu.be, shorts, embed, live)."""
    u = urlparse(url)
    host = (u.hostname or "").lower()
    vid = None
    if host.endswith("youtube.com"):
        vid = parse_qs(u.query).get("v", [None])[0]
        m = re.match(r"/(?:embed|shorts|live)/([\w-]{6,})", u.path)
        vid = vid or (m and m.group(1))
    elif host == "youtu.be":
        vid = u.path.strip("/").split("/")[0] or None
    return vid or None


def quick_job_id(url):
    """id задачи для YouTube без похода в сеть (для готовых видео — мгновенный ответ)."""
    vid = youtube_id(url)
    return f"youtube-{vid.lower()}" if vid else None


def canonical_url(url):
    """Адрес YouTube -> watch?v=ID, без &list=, &index=, &t= и т.п.

    Иначе видео, открытое из плейлиста, yt-dlp (с noplaylist и extract_flat) отдаёт
    ссылкой на видео (_type "url"), и оно ошибочно отвергается как плейлист.
    """
    vid = youtube_id(url)
    return f"https://www.youtube.com/watch?v={vid}" if vid else url


def resume_unfinished():
    """При старте сервера: незаконченные видео снова в очередь."""
    for f in sorted(CACHE.glob("*.json"), key=lambda f: f.stat().st_mtime):
        try:
            data = json.loads(f.read_text("utf-8"))
        except (OSError, ValueError):
            continue
        if data.get("complete", True) or data.get("stopped") or not data.get("url"):
            continue
        job = Job(f.stem, data["url"], 0)
        job._info = None  # данные видео запросим заново при скачивании
        job.requested = 0     # после всего, что выберут сейчас
        job.status = "paused"
        job.last_seen = 0     # распознаём, только когда снова откроют (или «Продолжить»)
        load_saved(job)
        jobs[job.id] = job
        print(f"[paused] {job.id}: {job.title} ({round(job.progress() * 100)}%)", flush=True)


_disk_meta = {}  # имя файла -> (mtime, сводка), чтобы не перечитывать JSON каждый раз


def list_jobs(limit=30):
    with jobs_lock:
        items = {j.id: j.summary() for j in jobs.values()}
    for f in CACHE.glob("*.json"):
        jid = f.stem
        if jid in items:
            continue
        mtime = f.stat().st_mtime
        cached = _disk_meta.get(f.name)
        if not cached or cached[0] != mtime:
            try:
                d = json.loads(f.read_text("utf-8"))
            except (OSError, ValueError):
                continue
            done = d.get("complete", True)
            cov = sum(b - a for a, b in d.get("covered", []))
            cached = (mtime, {"id": jid, "url": d.get("url"), "title": d.get("title"),
                              "status": "done" if done else "stopped", "error": None,
                              "duration": d.get("duration"),
                              "progress": 1.0 if done else round(cov / (d.get("duration") or 1), 4),
                              "updated": mtime})
            _disk_meta[f.name] = cached
        items[jid] = cached[1]
    active = {"downloading": 0, "transcribing": 0, "queued": 1, "paused": 1}
    return sorted(items.values(),
                  key=lambda j: (active.get(j["status"], 2), -j["updated"]))[:limit]


# ---------------------------------------------------------------- видео с компьютера

def local_path(url):
    """file:///… -> путь к видео на этом компьютере (иначе None)."""
    if not url or not url.startswith("file:"):
        return None
    return Path(url2pathname(urlparse(url).path))


def local_job_id(path):
    """Один и тот же файл — одна задача (по пути и размеру; mtime при копировании меняется)."""
    p = Path(path).resolve()
    h = hashlib.sha1(f"{str(p).lower()}|{p.stat().st_size}".encode("utf-8")).hexdigest()[:12]
    return f"local-{h}"


def submit_local(path, start=0, background=True):
    """Видео с диска: без скачивания и без вкладки — распознаём в фоне."""
    path = Path(path)
    if not path.is_file():
        raise ValueError(t("local_missing", path=path))
    jid = local_job_id(path)
    deleted_ids.discard(jid)
    with jobs_lock:
        job = jobs.get(jid)
        if job and job.status in ("error", "stopped"):
            job = None
        if job is None:
            job = Job(jid, path.resolve().as_uri(), start)
            job.title = path.stem
            job._info = None
            load_saved(job)
            jobs[jid] = job
        job.focus = max(0.0, float(start or 0))
        job.updated = time.time()
        job.pinned = True  # вкладки у такого видео нет — смотреть «зрителя» нечего
        prioritize(job)
    print(f"[local] {jid}: {path}", flush=True)
    with work_cv:
        work_cv.notify_all()
    return job


def submit(url, start, background=False):
    if local_path(url):
        return submit_local(local_path(url), start, background)
    url = canonical_url(url)
    start = max(0.0, float(start or 0))
    qid0 = quick_job_id(url)
    if qid0:
        deleted_ids.discard(qid0)
    # быстрый путь: видео уже в памяти или полностью готово на диске — без сети
    qid = quick_job_id(url)
    if qid:
        with jobs_lock:
            job = jobs.get(qid)
            if job and job.status not in ("error", "stopped"):
                job.focus = start
                job.updated = time.time()
                job.pinned = job.pinned or background
                prioritize(job)
                with work_cv:
                    work_cv.notify_all()
                return job
        if not job:
            probe = Job(qid, url, start)
            if load_saved(probe):
                with jobs_lock:
                    jobs.setdefault(qid, probe)
                    return jobs[qid]

    jid, info = job_id_for(url)
    deleted_ids.discard(jid)
    with jobs_lock:
        job = jobs.get(jid)
        if job and job.status in ("error", "stopped"):
            job = None  # повторная попытка / продолжение: сохранённое подхватит load_saved
        if job:
            job.focus = start
            job.updated = time.time()
        else:
            job = Job(jid, url, start)
            job.title = info.get("title")
            job.duration = info.get("duration")
            job._info = info
            load_saved(job)  # полностью готово -> done, частично -> продолжим с места
            jobs[jid] = job
        job.pinned = job.pinned or background
        prioritize(job)
    with work_cv:
        work_cv.notify_all()
    return job


def download(job):
    lp = local_path(job.url)
    if lp is not None:
        # видео с компьютера: ничего не качаем, звук читаем прямо из файла
        if not lp.is_file():
            raise FileNotFoundError(t("local_missing", path=lp))
        job.status = "transcribing"
        job.updated = time.time()
        audio = decode_audio(lp, sampling_rate=SR)
        job.duration = len(audio) / SR
        return str(lp), audio
    job.status = "downloading"
    job.updated = time.time()
    with yt_dlp.YoutubeDL(ydl_opts()) as ydl:
        if job._info is None:
            info = ydl.extract_info(job.url, download=True)
        else:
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


def fill_gap(job, model, audio, a, b):
    """Распознать пустоту [a, b] заново короткими кусками.

    Whisper на 90-секундном куске иногда молча пропускает целый диалог (видео без субтитров
    по полминуты), а на кусках по 15 с находит его. В настоящей тишине и музыке он «слышит»
    дежурные фразы — их отбрасываем.
    """
    t = a
    while t < b - 0.5:
        if interrupted(job):
            return
        e = min(t + GAP_PIECE, b)
        nxt = e
        for s in model.transcribe(audio[int(t * SR): int(e * SR)], LANGUAGE):
            # фразу на стыке не режем: следующий кусок начнём с неё
            if e < b and t + s.end > e - 1.0 and s.start > 1.0:
                nxt = t + s.start
                break
            text = s.text.strip()
            if (not text or (s.no_speech_prob > 0.6 and s.avg_logprob < -1.0)
                    or re.sub(r"[^\w\s]", "", to_script(text, "latin")).strip().lower() in GAP_HALLUCINATIONS):
                continue
            cues = split_cues(s, t)
            with job.lock:
                job.segments.extend(cues)
        t = nxt
    print(f"[job] {job.id}: пустота {a:.0f}–{b:.0f} с распознана заново", flush=True)


def drop_from_stretched_word(seg):
    """Обрезать сегмент перед словом длиннее MAX_WORD_SEC -> (сегмент или None, начало слова).

    Такое слово значит, что Whisper пропустил речь (одно слово на экране 13 с, реплики потеряны).
    Слово в первую секунду куска не трогаем: кусок и так начинается с него, иначе крутились бы
    на месте.
    """
    words = seg.words or []
    for i, w in enumerate(words):
        if w.end - w.start > MAX_WORD_SEC and w.start > 1.0:
            kept = words[:i]
            if not kept:
                return None, w.start
            return SimpleNamespace(start=seg.start, end=kept[-1].end,
                                   text="".join(x.word for x in kept), words=kept,
                                   no_speech_prob=seg.no_speech_prob,
                                   avg_logprob=seg.avg_logprob), w.start
    return seg, None


def finish_stopped(job, path):
    """Остановлено пользователем: сохраняем прогресс, аудио оставляем для продолжения."""
    job.status = "stopped"
    job.updated = time.time()
    save_progress(job)
    print(f"[job] {job.id} остановлено на {round(job.progress() * 100)}%", flush=True)


def stop_job(job):
    job.stop_requested = True
    if job.status in ("queued", "paused"):  # сейчас не распознаётся — останавливаем сразу
        job.status = "stopped"
        job.updated = time.time()
        if job.segments or transcript_path(job.id).exists():
            save_progress(job)


def interrupted(job):
    return job.stop_requested or job.preempt or paused_all or not job.watched()


def pause_reason(job):
    if job.status not in ("paused", "queued"):
        return None
    if paused_all:
        return "all"
    if not job.watched():
        return "no_viewer"
    return "preempt" if job.status == "paused" else None


deleted_ids = set()  # удалённые: вкладке отвечаем «удалено», а не «нет такой задачи» (иначе она поставит заново)


def remove_files(jid):
    """Субтитры и скачанное аудио этого видео (имя аудио — в исходном регистре id)."""
    for f in CACHE.iterdir():
        if f.name.lower().startswith(jid + "."):  # .json, .webm, .m4a, .part, .tmp
            try:
                f.unlink()
            except OSError:
                pass  # аудио может ещё скачиваться — удалим в finish_interrupted


def delete_job(jid):
    """Удалить полностью: остановить, стереть субтитры и аудио, убрать из списка."""
    forget_crashes(jid)
    with jobs_lock:
        job = jobs.pop(jid, None)
    if job:
        job.deleted = True
        job.stop_requested = True
        job.status = "deleted"
    deleted_ids.add(jid)
    _disk_meta.pop(f"{jid}.json", None)
    remove_files(jid)
    print(f"[job] {jid} удалено", flush=True)


def redo_job(jid, start=0):
    """Распознать заново: как «удалить» и выбрать видео снова, одним действием.
    start — где сейчас смотрят: оттуда распознаём в первую очередь."""
    with jobs_lock:
        old = jobs.get(jid)
    url = old.url if old else None
    if not url:
        try:
            url = json.loads(transcript_path(jid).read_text("utf-8")).get("url")
        except (OSError, ValueError):
            url = None
    if not url:
        raise KeyError(jid)
    delete_job(jid)
    # прежний проход должен выйти: уходя, он стирает файлы видео — а это уже были бы новые
    if old is not None:
        old.idle.wait(timeout=30)
    remove_files(jid)
    print(f"[job] {jid} распознаю заново", flush=True)
    return submit(url, start, background=True)


def finish_interrupted(job):
    """Остановка пользователем или пауза ради другого видео: прогресс на диск,
    аудио остаётся (продолжение его не перекачивает)."""
    if job.deleted:
        remove_files(job.id)  # аудио могло быть занято, пока шло скачивание
        return
    if job.stop_requested:
        job.status = "stopped"
        what = "остановлено"
    else:
        job.status = "paused"
        what = ("на паузе (общая пауза)" if paused_all else
                "на паузе (выбрано другое видео)" if job.preempt else "на паузе (вкладку закрыли)")
    job.preempt = False
    job.updated = time.time()
    save_progress(job)
    print(f"[job] {job.id} {what} на {round(job.progress() * 100)}%", flush=True)


def run_job(job):
    path, audio = download(job)
    if interrupted(job):
        return finish_interrupted(job)
    job.status = "transcribing"
    job.updated = time.time()
    model = get_model()
    while True:
        if interrupted(job):
            return finish_interrupted(job)
        with job.lock:
            p = job.next_point()
        if p is None:
            break
        limit = job.next_covered_start(p)
        end = min(p + CHUNK, limit)
        is_edge = end >= limit  # дальше уже распознано или конец файла
        piece = audio[int(p * SR): int(end * SR)]
        segments = model.transcribe(piece, LANGUAGE)
        done_to = p
        cut = False
        heard_to = p     # конец последней реплики: пустоты после неё проверяем отдельно
        gaps = []
        for s in segments:
            if interrupted(job):
                cut = True  # прервали посреди куска
                break
            a, b = p + s.start, p + s.end
            if not is_edge and b > end - TAIL:
                break
            s, skipped = drop_from_stretched_word(s)
            if skipped:
                # Whisper растянул слово на секунды и пропустил речь: принимаем текст до
                # него, а с этого места распознаём заново следующим куском
                print(f"[job] {job.id}: на {p + skipped:.0f} с пропущена речь — распознаю заново",
                      flush=True)
                b = p + skipped
            if s is not None and p + s.start - heard_to > GAP_SEC:
                gaps.append((heard_to, p + s.start))
            if s is not None and s.text.strip() and not (s.no_speech_prob > 0.6 and s.avg_logprob < -1.0):
                cues = split_cues(s, p)
                with job.lock:
                    job.segments.extend(cues)
                heard_to = max(heard_to, b)
            done_to = b
            if skipped:
                cut = True
                break
        if cut:
            pass  # распознано только до последнего сегмента — остальное доделаем потом
        elif is_edge:
            done_to = end
            if end - heard_to > GAP_SEC:
                gaps.append((heard_to, end))
        elif done_to <= p:
            done_to = end - TAIL  # Whisper не услышал речи: проверим короткими кусками
            if done_to - heard_to > GAP_SEC:
                gaps.append((heard_to, done_to))
        for a, b in gaps:
            fill_gap(job, model, audio, a, b)
        if done_to > p:
            with job.lock:
                job.mark(p, done_to)
        save_progress(job)
    save_progress(job, complete=True)
    job.status = "done"
    job.updated = time.time()
    # удаляем только своё скачанное аудио, а не видео пользователя с диска
    if Path(path).resolve().parent == CACHE.resolve():
        try:
            os.remove(path)
        except OSError:
            pass


# ---------------------------------------------------------------- вылеты
# Нативное падение (CUDA, ctranslate2) убивает процесс целиком, try/except его не ловит.
# Сторож (tray.py) перезапускает программу; чтобы видео, на котором она падает, не роняло её
# по кругу, перед распознаванием пишем метку. Перезапуск после вылета с меткой на месте —
# на этом видео и упали; после CRASH_LIMIT таких падений видео получает ошибку.
RUNNING_MARK = DATA / "running-job.json"
CRASHES = DATA / "crashes.json"
CRASH_LIMIT = 2


def crash_counts():
    try:
        return json.loads(CRASHES.read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def _save_crashes(d):
    try:
        CRASHES.write_text(json.dumps(d), "utf-8")
    except OSError:
        pass


def forget_crashes(jid):
    d = crash_counts()
    if d.pop(jid, None) is not None:
        _save_crashes(d)


def note_crash(after_crash):
    """При старте: метка осталась — прошлый процесс не дошёл до конца распознавания."""
    try:
        jid = json.loads(RUNNING_MARK.read_text("utf-8"))["id"]
    except (OSError, ValueError, KeyError):
        return
    clear_running()
    if not after_crash:
        return  # выключили компьютер / сняли процесс — это не вылет
    d = crash_counts()
    d[jid] = d.get(jid, 0) + 1
    _save_crashes(d)
    print(f"[crash] прошлый процесс упал, распознавая {jid} (раз {d[jid]} из {CRASH_LIMIT})", flush=True)


def set_running(jid):
    try:
        RUNNING_MARK.write_text(json.dumps({"id": jid, "at": time.time()}), "utf-8")
    except OSError:
        pass


def clear_running():
    try:
        RUNNING_MARK.unlink(missing_ok=True)
    except OSError:
        pass


current_job = None  # что распознаётся прямо сейчас
paused_all = False  # общая пауза (трей / popup): ничего не распознаём


def set_paused_all(on):
    global paused_all
    paused_all = bool(on)
    print(f"[server] общая пауза {'включена' if paused_all else 'снята'}", flush=True)
    with work_cv:
        work_cv.notify_all()


def prioritize(job):
    """Пользователь выбрал это видео: оно первое, текущее (другое) — на паузу."""
    if job.status in ("done", "error", "stopped"):
        return
    job.requested = time.time()
    job.last_seen = time.time()
    cur = current_job
    if cur is not None and cur is not job and cur.status in ("downloading", "transcribing"):
        cur.preempt = True


def worker():
    """Поток распознавания. Ошибка вне задачи (выбор следующей и т.п.) не должна его убить:
    тогда бы всё молча встало — пишем в журнал и продолжаем."""
    while True:
        try:
            _worker_loop()
        except Exception as e:
            logs.error("поток распознавания", e)
            time.sleep(1)


def _worker_loop():
    while True:
        with work_cv:
            job = None
            while job is None:
                pending = [] if paused_all else [
                    j for j in jobs.values() if j.status in ("queued", "paused") and j.watched()]
                if pending:
                    job = max(pending, key=lambda j: j.requested)  # последнее выбранное — первым
                else:
                    work_cv.wait(timeout=10)
        global current_job
        current_job = job
        t0 = time.time()
        if crash_counts().get(job.id, 0) >= CRASH_LIMIT:
            print(f"[crash] {job.id}: программа падала на этом видео {CRASH_LIMIT} раза — не распознаю",
                  flush=True)
            job.status = "error"
            job.error = t("crashed_job")
            job.updated = time.time()
            current_job = None
            continue
        print(f"[job] {job.id}: {job.title}", flush=True)
        job.idle.clear()
        set_running(job.id)
        try:
            run_job(job)
            if job.deleted:
                remove_files(job.id)
            elif job.status == "done":
                forget_crashes(job.id)
                print(f"[job] {job.id} готово за {time.time() - t0:.0f} с", flush=True)
        except Exception as e:
            logs.error(f"задача {job.id}", e)
            job.status = "error"
            job.error = str(e)
            job.updated = time.time()
        finally:
            clear_running()
            current_job = None
            job.idle.set()


# ---------------------------------------------------------------- HTTP


ROOT = Path(__file__).resolve().parent.parent   # рядом лежат guide.html и extension/
EXT_DIR = ROOT / "extension"   # трей заменяет на копию, которую видит пользователь (Mac)
EXT_SEEN = DATA / ".extension-seen"  # расширение хоть раз обращалось к серверу
# страница программы (guide.html) и то, что она подключает из extension/
STATIC = {"/": "guide.html", "/guide.html": "guide.html",
          "/extension/i18n.js": "extension/i18n.js",
          "/extension/icons/icon32.png": "extension/icons/icon32.png",
          "/extension/icons/icon128.png": "extension/icons/icon128.png"}
MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
        ".png": "image/png"}


class _Server(ThreadingHTTPServer):
    # На Windows SO_REUSEADDR (по умолчанию у HTTPServer) разрешает второму процессу занять
    # тот же порт: второй экземпляр программы запускался «успешно» — с ещё одной моделью
    # в видеопамяти и вторым значком. Там нужен эксклюзивный порт.
    allow_reuse_address = sys.platform != "win32"
    # очередь подключений (по умолчанию 5): popup, страница и вкладки опрашивают сервер разом
    request_queue_size = 64
    daemon_threads = True

    def server_bind(self):
        if sys.platform == "win32":
            import socket
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class Handler(BaseHTTPRequestHandler):
    def send_file(self, rel):
        try:
            body = (ROOT / rel).read_bytes()
        except OSError:
            return self.send(404, {"error": "not found"})
        self.send_response(200)
        self.send_header("Content-Type", MIME.get(Path(rel).suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_download(self, body, ctype, name):
        ext = Path(name).suffix
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Disposition",
                         f"attachment; filename=\"subtitles{ext}\"; filename*=UTF-8''{quote(name)}")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._safe(self._get)

    def _get(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path in STATIC:
            return self.send_file(STATIC[u.path])
        if u.path == "/app/info":
            return self.send(200, {"version": VERSION, "ext_path": str(EXT_DIR), "data": str(DATA),
                                   "platform": sys.platform,
                                   "extension_seen": EXT_SEEN.exists(), "device": DEVICE_INFO})
        m = re.fullmatch(r"/jobs/([\w.-]+)/srt", u.path)
        if m:
            import export
            data = transcript_for(m.group(1), q.get("script", ["latin"])[0])
            if data is None:
                return self.send(404, {"error": t("no_job"), "code": "no_job"})
            if not data["segments"]:
                return self.send(409, {"error": t("pdf_empty")})
            return self.send_download(export.make_srt(data["segments"]).encode("utf-8"),
                                      "application/x-subrip; charset=utf-8",
                                      export.filename(data["title"], ".srt"))
        if u.path == "/exports":
            return self.send(200, exports().status())
        m = re.fullmatch(r"/jobs/([\w.-]+)/pdf", u.path)
        if m:
            import export  # fpdf2 грузим только когда нужен PDF
            data = transcript_for(m.group(1), q.get("script", ["latin"])[0])
            if data is None:
                return self.send(404, {"error": t("no_job"), "code": "no_job"})
            if not data["segments"]:
                return self.send(409, {"error": t("pdf_empty")})
            body = export.make_pdf(data, q.get("lang", [None])[0])
            print(f"[pdf] {m.group(1)}: {len(data['segments'])} реплик, {len(body) // 1024} КБ", flush=True)
            return self.send_download(body, "application/pdf", export.filename(data["title"]))
        if u.path == "/health":
            return self.send(200, {"ok": True, "version": VERSION, "paused_all": paused_all,
                                   "model": MODEL_NAME.split("/")[-1], "engine": ENGINE,
                                   "device": DEVICE_INFO, "language": LANGUAGE,
                                   "model_state": model_state["state"],
                                   "model_error": model_state["error"]})
        if u.path == "/jobs":
            return self.send(200, {"jobs": list_jobs(), "paused_all": paused_all})
        m = re.fullmatch(r"/jobs/([\w.-]+)", u.path)
        if m:
            job = jobs.get(m.group(1))
            if not job:
                if m.group(1) in deleted_ids:
                    return self.send(410, {"error": t("deleted"), "code": "deleted"})
                return self.send(404, {"error": t("no_job"), "code": "no_job"})
            was_watched = job.watched()
            job.last_seen = time.time()
            if not was_watched and job.status in ("queued", "paused"):
                with work_cv:
                    work_cv.notify_all()  # вкладку снова открыли — продолжить сразу
            frm = int(q.get("from", ["0"])[0])
            script = q.get("script", ["latin"])[0]
            return self.send(200, job.to_json(frm, script))
        self.send(404, {"error": "not found"})

    def do_POST(self):
        self._safe(self._post)

    def _safe(self, fn):
        # Только наш адрес: чужой сайт с DNS-записью на 127.0.0.1 (DNS rebinding) приходит
        # со своим именем в Host — ему ни страницы, ни списка видео
        host = (self.headers.get("Host") or "").lower()
        if host not in (f"127.0.0.1:{PORT}", f"localhost:{PORT}"):
            return self.send(403, {"error": "forbidden host"})
        if (self.headers.get("Origin") or "").startswith("chrome-extension://") and not EXT_SEEN.exists():
            try:
                EXT_SEEN.touch()
            except OSError:
                pass
        try:
            fn()
        except (ConnectionError, TimeoutError):
            pass  # вкладку закрыли посреди ответа
        except Exception as e:
            logs.error(f"{self.command} {self.path}", e)
            try:
                self.send(500, {"error": str(e)})
            except Exception:
                pass

    def _post(self):
        path = urlparse(self.path).path
        # Только JSON: такой запрос чужой сайт не отправит без CORS-разрешения,
        # а мы его не даём. Расширение (host_permissions) и установщик — могут.
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            return self.send(415, {"error": t("json_only")})
        if path == "/shutdown":
            self.send(200, {"ok": True})
            threading.Thread(target=on_shutdown, daemon=True).start()
            return
        if path == "/local/pick":
            import video
            try:
                picked = video.pick_file(t("pick_title"))
            except video.PickerBusy:
                return self.send(409, {"error": t("pick_busy")})
            if not picked:
                return self.send(200, {"cancelled": True})
            try:
                return self.send(200, submit_local(picked).summary())
            except ValueError as e:
                return self.send(400, {"error": str(e)})
        # видео с дорожками субтитров; /mp4 — старый адрес (MP4)
        m = re.fullmatch(r"/jobs/([\w.-]+)/(video|mp4)", path)
        if m:
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            fmt = "mp4" if m.group(2) == "mp4" else data.get("format")
            try:
                return self.send(200, exports().start(m.group(1), fmt))
            except KeyError:
                return self.send(404, {"error": t("no_job"), "code": "no_job"})
            except ValueError as e:
                return self.send(409, {"error": t("pdf_empty") if str(e) == "empty" else t("mp4_no_url")})
        m = re.fullmatch(r"/exports/([\w.-]+)/reveal", path)
        if m:
            f = exports().status().get(m.group(1), {}).get("file")
            if not f or not Path(f).exists():
                return self.send(404, {"error": t("mp4_missing")})
            import video
            video.reveal(f)
            return self.send(200, {"ok": True})
        m = re.fullmatch(r"/jobs/([\w.-]+)/delete", path)
        if m:
            delete_job(m.group(1))
            return self.send(200, {"ok": True})
        m = re.fullmatch(r"/jobs/([\w.-]+)/redo", path)
        if m:
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            try:
                job = redo_job(m.group(1), data.get("start", 0))
            except KeyError:
                return self.send(404, {"error": t("no_job"), "code": "no_job"})
            except Exception as e:
                return self.send(400, {"error": str(e)})
            return self.send(200, job.summary())
        if path == "/pause_all":
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            set_paused_all(data.get("paused", True))
            return self.send(200, {"paused_all": paused_all})
        m = re.fullmatch(r"/jobs/([\w.-]+)/detach", path)
        if m:
            job = jobs.get(m.group(1))
            if job and not job.pinned:
                job.last_seen = 0  # вкладку закрыли: распознавание встанет на паузу
            return self.send(200, {"ok": True})
        m = re.fullmatch(r"/jobs/([\w.-]+)/stop", path)
        if m:
            job = jobs.get(m.group(1))
            if not job:
                return self.send(404, {"error": t("no_job"), "code": "no_job"})
            stop_job(job)
            return self.send(200, job.summary())
        m = re.fullmatch(r"/jobs/([\w.-]+)/focus", path)
        if m:
            job = jobs.get(m.group(1))
            if not job:
                return self.send(404, {"error": t("no_job"), "code": "no_job"})
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            job.focus = max(0.0, float(data.get("start", 0)))
            job.last_seen = time.time()
            return self.send(200, {"ok": True})
        if path != "/jobs":
            return self.send(404, {"error": "not found"})
        try:
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            job = submit(data["url"], data.get("start", 0), bool(data.get("background")))
            self.send(200, job.to_json(frm=10**9))
        except Exception as e:
            self.send(400, {"error": str(e)})

    def log_message(self, *args):
        pass


_exports = None


def exports():
    """MP4 с субтитрами (video.py грузим при первом обращении)."""
    global _exports
    if _exports is None:
        import video
        _exports = video.Exports(ffmpeg=FFMPEG, ydl_opts=ydl_opts, transcript=transcript_for,
                                 work_dir=CACHE)
    return _exports


def on_shutdown():
    """Заменяется треем; без трея — просто выходим."""
    os._exit(0)


def start(preload=True, after_crash=False):
    """Запустить сервер в фоновых потоках. Возвращает объект сервера (для shutdown).
    after_crash — сторож перезапустил нас после вылета.
    Порт занят (уже запущены) — OSError, до загрузки модели и очереди."""
    httpd = _Server((HOST, PORT), Handler)
    note_crash(after_crash)
    resume_unfinished()
    threading.Thread(target=worker, name="worker", daemon=True).start()
    if preload:
        def _preload():
            try:
                get_model()
            except Exception as e:
                logs.error("загрузка модели", e)
        threading.Thread(target=_preload, daemon=True).start()
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    print(f"Сервер субтитров: http://{HOST}:{PORT}  ({MODEL_NAME}, {DEVICE_INFO}, язык {LANGUAGE})",
          flush=True)
    print(f"Данные: {DATA}", flush=True)
    return httpd


def main():
    logs.setup(DATA, to_file=sys.stdout is None)
    start(preload="--no-preload" not in sys.argv)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
