"""MP4 с дорожками субтитров: скачать видео (до 1080p, H.264 — открывается везде) и добавить
субтитры отдельными дорожками (Latinica и Ћирилица) без пережатия.

Готовый файл кладём в «Загрузки»: он на 1–2 ГБ, гонять его ещё раз через браузер незачем.
"""

import shutil
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

import export

# H.264 + AAC (m4a) в MP4 играют QuickTime, телефоны и телевизоры; VP9/AV1 — не везде
VIDEO_FORMAT = ("bv*[vcodec^=avc1][height<=1080]+ba[ext=m4a]/"
                "b[ext=mp4][vcodec^=avc1][height<=1080]/"
                "bv*[height<=1080]+ba/b")
TRACKS = [("latin", "Latinica"), ("cyrillic", "Ћирилица")]
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def downloads_dir():
    """Папка «Загрузки» пользователя (на Windows её могут перенести — спрашиваем систему)."""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes
            guid = ctypes.c_byte * 16
            # FOLDERID_Downloads {374DE290-123F-4565-9164-39C4925E467B}
            fid = guid(*bytes.fromhex("90E24D373F126545916439C4925E467B"))
            p = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(fid, 0, None, ctypes.byref(p)) == 0:
                path = Path(p.value)
                ctypes.windll.ole32.CoTaskMemFree(p)
                return path
        except Exception:
            pass
    return Path.home() / "Downloads"


def unique_path(folder, name):
    p = folder / name
    i = 2
    while p.exists():
        p = folder / f"{Path(name).stem} ({i}){Path(name).suffix}"
        i += 1
    return p


def reveal(path):
    """Показать файл в Проводнике / Finder."""
    path = Path(path)
    if sys.platform == "win32":
        subprocess.Popen(["explorer", f"/select,{path}"], creationflags=NO_WINDOW)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path.parent)])


class Exports:
    """Задачи «MP4 с субтитрами», по одной на видео; идут в своих потоках, параллельно
    с распознаванием (сеть и диск, а не видеокарта)."""

    def __init__(self, *, ffmpeg, ydl_opts, transcript, work_dir, out_dir=None, download=None):
        self.ffmpeg = ffmpeg
        self.ydl_opts = ydl_opts          # (**extra) -> опции yt-dlp
        self.transcript = transcript      # (jid, script) -> dict | None
        self.work = Path(work_dir)
        self.out_dir = out_dir            # None — «Загрузки»
        self.download_video = download or self._download_video
        self.items = {}
        self.lock = threading.Lock()

    # ------------------------------------------------------------ состояние

    def status(self):
        with self.lock:
            return {jid: dict(v) for jid, v in self.items.items()}

    def _set(self, jid, **kw):
        with self.lock:
            self.items.setdefault(jid, {}).update(kw, updated=time.time())

    def start(self, jid):
        data = self.transcript(jid, "latin")
        if data is None:
            raise KeyError(jid)
        if not data["segments"]:
            raise ValueError("empty")
        if not data.get("url"):
            raise ValueError("no_url")
        with self.lock:
            cur = self.items.get(jid)
            if cur and cur.get("state") in ("downloading", "muxing"):
                return dict(cur)  # уже идёт
            self.items[jid] = {"state": "downloading", "progress": 0.0, "error": None,
                               "file": None, "updated": time.time()}
        threading.Thread(target=self._run, args=(jid, data), name=f"mp4-{jid}", daemon=True).start()
        return self.status()[jid]

    # ------------------------------------------------------------ работа

    def _run(self, jid, data):
        tmp = self.work / f"mp4-{jid}"
        try:
            shutil.rmtree(tmp, ignore_errors=True)
            tmp.mkdir(parents=True)
            print(f"[mp4] {jid}: скачиваю видео", flush=True)
            src = self.download_video(data["url"], tmp, lambda p: self._set(jid, progress=round(p, 4)))
            self._set(jid, state="muxing", progress=1.0)
            subs = []
            for script, _ in TRACKS:
                segs = self.transcript(jid, script)["segments"]
                f = tmp / f"{script}.srt"
                f.write_text(export.make_srt(segs), "utf-8")
                subs.append(f)
            out_dir = Path(self.out_dir) if self.out_dir else downloads_dir()
            out_dir.mkdir(parents=True, exist_ok=True)
            out = unique_path(out_dir, export.filename(data.get("title"), ".mp4"))
            self.mux(src, subs, tmp / "out.mp4")
            shutil.move(str(tmp / "out.mp4"), out)
            self._set(jid, state="done", file=str(out), size=out.stat().st_size)
            print(f"[mp4] {jid}: готово — {out} ({out.stat().st_size // 2**20} МБ)", flush=True)
        except Exception as e:
            traceback.print_exc()
            self._set(jid, state="error", error=str(e)[:300])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def _download_video(self, url, folder, on_progress):
        import yt_dlp
        sizes = {}  # файл -> (скачано, всего): видео и аудио качаются по очереди

        def hook(d):
            if d.get("status") not in ("downloading", "finished"):
                return
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = total if d["status"] == "finished" else d.get("downloaded_bytes") or 0
            sizes[d.get("filename")] = (done, total)
            got = sum(a for a, _ in sizes.values())
            want = sum(b for _, b in sizes.values())
            if want:
                # второй поток (аудио) ещё не начат — не показываем 100% после видео
                on_progress(min(got / want, 1.0) * (1.0 if len(sizes) > 1 else 0.9))

        opts = self.ydl_opts(format=VIDEO_FORMAT, merge_output_format="mp4",
                             outtmpl=str(folder / "video.%(ext)s"), progress_hooks=[hook],
                             ffmpeg_location=self.ffmpeg)
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
        files = [Path(d["filepath"]) for d in info.get("requested_downloads", []) if d.get("filepath")]
        if not files or not files[0].exists():
            files = sorted(folder.glob("video.*"))
        if not files:
            raise RuntimeError("yt-dlp не сохранил видео")
        return files[0]

    def mux(self, src, subs, out):
        """Видео и звук как есть (-c copy) + дорожки субтитров mov_text (родной формат MP4)."""
        cmd = [self.ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(src)]
        for f in subs:
            cmd += ["-i", str(f)]
        cmd += ["-map", "0:v:0", "-map", "0:a:0?"]
        for i in range(len(subs)):
            cmd += ["-map", f"{i + 1}:0"]
        cmd += ["-c:v", "copy", "-c:a", "copy", "-c:s", "mov_text"]
        for i, (_, title) in enumerate(TRACKS[:len(subs)]):
            cmd += [f"-metadata:s:s:{i}", "language=srp", f"-metadata:s:s:{i}", f"title={title}",
                    f"-metadata:s:s:{i}", f"handler_name={title}",  # имя дорожки в MP4 — handler_name
                    f"-disposition:s:{i}", "default" if i == 0 else "0"]
        cmd += ["-movflags", "+faststart", str(out)]
        r = subprocess.run(cmd, capture_output=True, text=True, creationflags=NO_WINDOW)
        if r.returncode != 0:
            raise RuntimeError(f"ffmpeg: {r.stderr.strip()[-300:]}")
