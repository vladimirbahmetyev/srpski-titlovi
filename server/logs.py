"""Журнал событий и ошибок: всё, что печатает программа, — в server.log с датой и временем.

- строки print / yt-dlp / traceback получают метку времени;
- необработанные ошибки любого потока пишутся с traceback ([error]), поток не «молча» умирает;
- нативное падение (CUDA, ctranslate2, abort) — стек всех потоков в crash.log (faulthandler);
- server.log больше LOG_MAX — переименовываем в server.log.1 (одна старая копия).
"""

import faulthandler
import os
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

LOG_MAX = 5 * 1024 * 1024

_crash_file = None  # держим открытым: faulthandler пишет в его дескриптор при падении


def data_dir():
    """Папка данных: субтитры, аудио, настройки, журналы."""
    if os.environ.get("SUBS_DATA"):
        return Path(os.environ["SUBS_DATA"])
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "SrpskiTitlovi"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "SrpskiTitlovi"
    return Path.home() / ".local" / "share" / "SrpskiTitlovi"


def append(data, line):
    """Дописать строку в server.log, не держа файл открытым (для сторожа: иначе
    рабочий процесс не сможет переименовать лог при ротации)."""
    try:
        Path(data).mkdir(parents=True, exist_ok=True)
        with open(Path(data) / "server.log", "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + line + "\n")
    except OSError:
        pass


def alert(title, text):
    """Окно с сообщением, когда значка в трее уже нет (программа не поднимается)."""
    try:
        if sys.platform == "win32":
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, text, title, 0x30)  # MB_ICONWARNING
        elif sys.platform == "darwin":
            q = text.replace("\\", "\\\\").replace('"', '\\"')
            subprocess.run(["osascript", "-e", f'display alert "{title}" message "{q}"'], timeout=600)
    except Exception:
        pass


class _Stamped:
    """Поток вывода, который ставит время в начало каждой строки."""

    def __init__(self, f):
        self._f = f
        self._bol = True  # следующий символ — начало строки
        self._lock = threading.Lock()

    def write(self, s):
        if not s:
            return 0
        # прогресс-строки с \r (yt-dlp, tqdm) в файле превращаются в мусор — оставляем последнюю
        s = s.replace("\r\n", "\n")
        if "\r" in s:
            s = s.rsplit("\r", 1)[1]
            if not s:
                return 0
        out = []
        with self._lock:
            for line in s.splitlines(keepends=True):
                if self._bol:
                    out.append(time.strftime("%Y-%m-%d %H:%M:%S "))
                out.append(line)
                self._bol = line.endswith("\n")
            self._f.write("".join(out))
        return len(s)

    def flush(self):
        self._f.flush()

    def isatty(self):
        return False

    def fileno(self):
        return self._f.fileno()

    @property
    def encoding(self):
        return self._f.encoding

    def __getattr__(self, name):
        return getattr(self._f, name)


def _rotate(path):
    try:
        if path.exists() and path.stat().st_size > LOG_MAX:
            old = path.with_name(path.name + ".1")
            old.unlink(missing_ok=True)
            path.rename(old)
    except OSError:
        pass


def error(where, exc=None):
    """Записать ошибку с traceback; поток при этом продолжает работу."""
    if exc is None:
        exc = sys.exc_info()[1]
    tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)) if exc else ""
    print(f"[error] {where}: {exc!r}\n{tb}", end="" if tb.endswith("\n") else "\n", flush=True)


def setup(data_dir, to_file=True):
    """Подключить журнал. to_file=False — оставить консоль (запуск из терминала),
    но ловушки ошибок и crash.log всё равно включить."""
    global _crash_file
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    if to_file:
        log = data_dir / "server.log"
        _rotate(log)
        f = open(log, "a", encoding="utf-8", buffering=1)
        # вывод нативных библиотек (CUDA, ctranslate2, ffmpeg) идёт мимо sys.stdout — прямо в
        # дескрипторы 1 и 2; без консоли он терялся, а в нём бывает причина падения
        try:
            os.dup2(f.fileno(), 1)
            os.dup2(f.fileno(), 2)
        except OSError:
            pass
        sys.stdout = sys.stderr = _Stamped(f)
    elif sys.stdout is not None and not isinstance(sys.stdout, _Stamped):
        sys.stdout = _Stamped(sys.stdout)
        sys.stderr = _Stamped(sys.stderr) if sys.stderr is not None else sys.stdout

    crash = data_dir / "crash.log"
    _rotate(crash)
    try:
        _crash_file = open(crash, "a", encoding="utf-8")
        _crash_file.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} запуск, pid {__import__('os').getpid()}\n")
        _crash_file.flush()
        faulthandler.enable(file=_crash_file, all_threads=True)
    except OSError:
        pass

    def excepthook(tp, value, tb):
        if issubclass(tp, KeyboardInterrupt):
            return sys.__excepthook__(tp, value, tb)
        print(f"[error] необработанная ошибка: {value!r}\n"
              + "".join(traceback.format_exception(tp, value, tb)), end="", flush=True)

    def thread_excepthook(args):
        if args.exc_type is SystemExit:
            return
        name = args.thread.name if args.thread else "?"
        print(f"[error] поток {name}: {args.exc_value!r}\n"
              + "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)),
              end="", flush=True)

    sys.excepthook = excepthook
    threading.excepthook = thread_excepthook
