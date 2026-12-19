"""MP4 с дорожками субтитров: скачать видео (до 1080p, H.264 — открывается везде) и добавить
субтитры отдельными дорожками (Latinica и Ћирилица) без пережатия.

Готовый файл кладём в «Видео» › Srpski titlovi: он на 1–2 ГБ, гонять его ещё раз через браузер
незачем. Своё видео с диска — рядом с исходником.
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
# Встроенные дорожки субтитров Windows (Медиаплеер, «Кино и ТВ») видит только в MKV: в MP4 —
# ни одной (проверено через Windows.Media: MediaPlaybackItem.TimedMetadataTracks). iPhone и
# QuickTime, наоборот, MKV не открывают. Поэтому формат выбирают: по умолчанию MKV на Windows.
FORMATS = ("mkv", "mp4")
DEFAULT_FORMAT = "mkv" if sys.platform == "win32" else "mp4"
# SRT рядом с видео: Медиаплеер Windows дорожки субтитров внутри MP4 не видит, а файл
# с тем же именем подхватывает сам (латиница); кириллицу выбирают в «Choose subtitle file»
SIDE_SRT = [("latin", ".srt"), ("cyrillic", ".sr-Cyrl.srt")]
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


OUT_FOLDER = "Srpski titlovi"


def _known_folder(guid_hex):
    """Папка Windows по её GUID (пользователь мог её перенести — спрашиваем систему)."""
    import ctypes
    fid = (ctypes.c_byte * 16)(*bytes.fromhex(guid_hex))
    p = ctypes.c_wchar_p()
    if ctypes.windll.shell32.SHGetKnownFolderPath(fid, 0, None, ctypes.byref(p)) != 0:
        return None
    try:
        return Path(p.value)
    finally:
        ctypes.windll.ole32.CoTaskMemFree(p)


def videos_dir():
    """«Видео» пользователя (Windows — FOLDERID_Videos, Mac — ~/Movies)."""
    if sys.platform == "win32":
        try:
            # FOLDERID_Videos {18989B1D-99B5-455B-841C-AB7C74E4DDFC}, байты в порядке GUID
            p = _known_folder("1D9B9818B5995B45841CAB7C74E4DDFC")
            if p:
                return p
        except Exception:
            pass
        return Path.home() / "Videos"
    if sys.platform == "darwin":
        return Path.home() / "Movies"
    return Path.home() / "Videos"


def downloads_dir():
    """«Загрузки» — запасная папка, если в «Видео» или рядом с исходником писать нельзя."""
    if sys.platform == "win32":
        try:
            # FOLDERID_Downloads {374DE290-123F-4565-9164-39C4925E467B}
            p = _known_folder("90E24D373F126545916439C4925E467B")
            if p:
                return p
        except Exception:
            pass
    return Path.home() / "Downloads"


def out_dir_default():
    return videos_dir() / OUT_FOLDER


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
        # строкой, а не списком: Python взял бы в кавычки весь «/select,путь с пробелами», и
        # Проводник, не поняв его, открыл бы «Документы»; кавычки нужны только вокруг пути
        subprocess.Popen(f'explorer /select,"{path}"')
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path.parent)])


VIDEO_PATTERNS = "*.mp4 *.mkv *.webm *.mov *.avi *.m4v *.ts *.mp3 *.m4a *.wav *.flac *.ogg"


class PickerBusy(Exception):
    pass


_pick_lock = threading.Lock()


def pick_file(title):
    """Системное окно выбора видео на этом компьютере -> путь или None (отменили).

    Браузер путь к файлу не отдаёт (только содержимое), а копировать гигабайты незачем —
    поэтому окно открывает сервер: он и так работает у пользователя.
    """
    if not _pick_lock.acquire(blocking=False):
        raise PickerBusy()
    try:
        if sys.platform == "darwin":
            r = subprocess.run(["osascript", "-e",
                                f'POSIX path of (choose file with prompt "{title}" '
                                'of type {"public.movie", "public.audio"})'],
                               capture_output=True, text=True)
            return r.stdout.strip() or None
        if sys.platform == "win32":
            import tkinter
            from tkinter import filedialog
            root = tkinter.Tk()
            root.withdraw()
            root.attributes("-topmost", True)  # иначе окно откроется за браузером
            try:
                path = filedialog.askopenfilename(parent=root, title=title, filetypes=[
                    ("Video", VIDEO_PATTERNS), ("*", "*.*")])
            finally:
                root.destroy()
            return path or None
        r = subprocess.run(["zenity", "--file-selection", f"--title={title}"], capture_output=True, text=True)
        return r.stdout.strip() or None
    finally:
        _pick_lock.release()


def local_source(url):
    if url and url.startswith("file:"):
        from urllib.parse import urlparse
        from urllib.request import url2pathname
        return Path(url2pathname(urlparse(url).path))
    return None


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

    def start(self, jid, fmt=None):
        fmt = fmt if fmt in FORMATS else DEFAULT_FORMAT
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
            state = "muxing" if local_source(data["url"]) else "downloading"  # своё видео не качаем
            self.items[jid] = {"state": state, "progress": 0.0, "error": None, "format": fmt,
                               "file": None, "updated": time.time()}
        threading.Thread(target=self._run, args=(jid, data, fmt), name=f"video-{jid}", daemon=True).start()
        return self.status()[jid]

    # ------------------------------------------------------------ работа

    def _run(self, jid, data, fmt=DEFAULT_FORMAT):
        tmp = self.work / f"video-{jid}"
        try:
            shutil.rmtree(tmp, ignore_errors=True)
            tmp.mkdir(parents=True)
            local = local_source(data["url"])
            if local is not None:
                # своё видео с диска: не качаем, готовый файл — рядом с ним
                if not local.is_file():
                    raise FileNotFoundError(str(local))
                src = local
            else:
                print(f"[video] {jid}: скачиваю видео", flush=True)
                src = self.download_video(data["url"], tmp, lambda p: self._set(jid, progress=round(p, 4)))
            self._set(jid, state="muxing", progress=1.0)
            subs = []
            for script, _ in TRACKS:
                segs = self.transcript(jid, script)["segments"]
                f = tmp / f"{script}.srt"
                f.write_text(export.make_srt(segs), "utf-8")
                subs.append(f)
            out_dir = Path(self.out_dir) if self.out_dir else out_dir_default()
            name = export.filename(data.get("title"), "")
            if local is not None:
                out_dir, name = local.parent, f"{local.stem} (titlovi)"
            if fmt == "mkv":
                self.mux(src, subs, tmp / "out.mkv", sub_codec="srt")
                made, ext = tmp / "out.mkv", ".mkv"
            else:
                try:
                    self.mux(src, subs, tmp / "out.mp4")
                    made, ext = tmp / "out.mp4", ".mp4"
                except RuntimeError as e:
                    if local is None:
                        raise
                    # кодеки файла не помещаются в MP4 (бывает у MKV/AVI) — MKV с дорожками SRT
                    print(f"[video] {jid}: в MP4 не собрать ({e}) — делаю MKV", flush=True)
                    self.mux(src, subs, tmp / "out.mkv", sub_codec="srt")
                    made, ext = tmp / "out.mkv", ".mkv"
            try:
                out_dir.mkdir(parents=True, exist_ok=True)
                out = unique_path(out_dir, name + ext)
                shutil.move(str(made), out)
            except OSError:
                # в эту папку писать нельзя — в «Загрузки»
                out = unique_path(downloads_dir(), name + ext)
                shutil.move(str(made), out)
            # SRT рядом — только для MP4: Медиаплеер Windows дорожек внутри MP4 не видит. В MKV
            # они видны, а внешний SRT дал бы в плеере те же субтитры второй раз
            side = self.write_side_srt(jid, out) if ext == ".mp4" else []
            self._set(jid, state="done", file=str(out), format=ext[1:], size=out.stat().st_size,
                      srt=[str(f) for f in side])
            print(f"[video] {jid}: готово — {out} ({out.stat().st_size // 2**20} МБ)", flush=True)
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

    def write_side_srt(self, jid, video_file):
        """SRT рядом с видео, с тем же именем — для плееров, не читающих дорожки внутри файла."""
        made = []
        for script, suffix in SIDE_SRT:
            f = Path(video_file).with_name(Path(video_file).stem + suffix)
            f.write_text(export.make_srt(self.transcript(jid, script)["segments"]), "utf-8-sig")
            made.append(f)
        return made

    def mux(self, src, subs, out, sub_codec="mov_text"):
        """Видео и звук как есть (-c copy) + дорожки субтитров (mov_text — родной формат MP4)."""
        cmd = [self.ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(src)]
        for f in subs:
            cmd += ["-i", str(f)]
        cmd += ["-map", "0:v:0?", "-map", "0:a:0?"]  # у аудиофайла видео нет
        for i in range(len(subs)):
            cmd += ["-map", f"{i + 1}:0"]
        cmd += ["-c:v", "copy", "-c:a", "copy", "-c:s", sub_codec]
        for i, (_, title) in enumerate(TRACKS[:len(subs)]):
            cmd += [f"-metadata:s:s:{i}", "language=srp", f"-metadata:s:s:{i}", f"title={title}",
                    f"-metadata:s:s:{i}", f"handler_name={title}",  # имя дорожки в MP4 — handler_name
                    f"-disposition:s:{i}", "default" if i == 0 else "0"]
        if str(out).endswith(".mp4"):
            cmd += ["-movflags", "+faststart"]
        cmd += [str(out)]
        r = subprocess.run(cmd, capture_output=True, text=True, creationflags=NO_WINDOW)
        if r.returncode != 0:
            raise RuntimeError(f"ffmpeg: {r.stderr.strip()[-300:]}")
