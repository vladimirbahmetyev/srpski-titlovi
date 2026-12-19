"""Srpski titlovi: сервер субтитров с иконкой в трее (Windows) / строке меню (Mac)."""

import os
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent                      # рядом лежат extension/ и guide.html
APP_NAME = "SrpskiTitlovi"
PAGE_URL = f"http://127.0.0.1:{os.environ.get('SUBS_PORT', '8765')}/"  # страница программы
CHILD_ENV = "SRPSKI_CHILD"              # задан — мы рабочий процесс под присмотром сторожа
EXIT_ALREADY_RUNNING = 3                # порт занят: уже запущены, перезапускать не нужно

import logs  # noqa: E402


def supervise():
    """Сторож: запускает программу дочерним процессом и поднимает её снова после вылета.

    try/except не спасает от нативного падения (CUDA, ctranslate2: abort, 0xc0000409) —
    оно убивает весь процесс. Сторож маленький, без CUDA и моделей, ему падать не от чего.
    Код 0 — «Выход» или обновление, EXIT_ALREADY_RUNNING — второй запуск: тогда не перезапускаем.
    Больше MAX_CRASHES вылетов за CRASH_WINDOW — сдаёмся и показываем сообщение.
    """
    from i18n import t
    MAX_CRASHES, CRASH_WINDOW = 5, 600
    data = logs.data_dir()
    if already_running():
        # второй запуск (ярлык, «Пуск»): программа уже работает — просто показать её страницу
        logs.append(data, "[tray] уже запущены — открываю страницу программы")
        webbrowser.open(PAGE_URL)
        return EXIT_ALREADY_RUNNING
    crashes = []
    args = [a for a in sys.argv[1:] if a != "--after-crash"]
    while True:
        env = dict(os.environ, **{CHILD_ENV: "1"})
        t0 = time.time()
        try:
            code = subprocess.call([sys.executable, str(HERE / "tray.py"), *args], env=env)
        except OSError as e:
            logs.append(data, f"[crash] сторож: не удалось запустить программу: {e!r}")
            return 1
        if code in (0, EXIT_ALREADY_RUNNING):
            return code
        now = time.time()
        crashes = [c for c in crashes if now - c < CRASH_WINDOW] + [now]
        logs.append(data, f"[crash] программа завершилась с кодом {code & 0xFFFFFFFF:#x} через "
                          f"{now - t0:.0f} с; вылет {len(crashes)} из {MAX_CRASHES} за "
                          f"{CRASH_WINDOW // 60} мин — перезапускаю")
        if len(crashes) >= MAX_CRASHES:
            logs.append(data, "[crash] падает слишком часто — больше не перезапускаю")
            logs.alert("Srpski titlovi", t("crash_loop", log=data / "server.log"))
            return 1
        time.sleep(2)
        # обновлением после перезапуска считать не нужно; флаг — для уведомления «перезапущено»
        args = [a for a in sys.argv[1:] if a not in ("--after-crash", "--just-updated")] + ["--after-crash"]


TOAST_ID = APP_NAME  # AppUserModelID: под этим именем Windows хранит наши уведомления
TOAST_PS = r"""
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null
$x = New-Object Windows.Data.Xml.Dom.XmlDocument
$x.LoadXml($env:SRPSKI_TOAST)
$n = [Windows.UI.Notifications.ToastNotification]::new($x)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:SRPSKI_TOAST_ID).Show($n)
"""


def register_toast_id():
    """Регистрирует имя и значок программы для уведомлений (HKCU, без прав администратора)."""
    import winreg
    icon = ROOT / "extension" / "icons" / "icon128.png"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\AppUserModelId\{TOAST_ID}") as k:
        winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, "Srpski titlovi")
        if icon.exists():
            winreg.SetValueEx(k, "IconUri", 0, winreg.REG_SZ, str(icon))


def win_toast(text):
    """Уведомление Windows через WinRT (PowerShell). True — показано; False — пусть покажет трей."""
    from xml.sax.saxutils import escape
    try:
        register_toast_id()
        xml = ('<toast><visual><binding template="ToastGeneric">'
               f"<text>Srpski titlovi</text><text>{escape(text)}</text></binding></visual></toast>")
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", TOAST_PS],
                           env={**os.environ, "SRPSKI_TOAST": xml, "SRPSKI_TOAST_ID": TOAST_ID},
                           capture_output=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
        if r.returncode == 0:
            return True
        print(f"[tray] уведомление Windows не показано: {r.stderr.decode('utf-8', 'replace')[:300]}", flush=True)
    except Exception as e:  # noqa: BLE001 — уведомление не должно ронять программу
        print(f"[tray] уведомление Windows не показано: {e!r}", flush=True)
    return False


def already_running():
    import urllib.request
    try:
        with urllib.request.urlopen(PAGE_URL + "health", timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


if __name__ == "__main__" and not os.environ.get(CHILD_ENV) and "--no-supervisor" not in sys.argv:
    sys.exit(supervise())

import server  # noqa: E402  (сначала импорт: он знает, где папка данных)

LOG = server.DATA / "server.log"
# без консоли (pythonw / .app) пишем вывод в лог, иначе print и yt-dlp падают
logs.setup(server.DATA, to_file=sys.stdout is None or not sys.stdout.isatty()
           or bool(os.environ.get("SUBS_LOG")))

def windows_look():
    """Чёткое меню на экранах с масштабом (4K, 150%) и тёмная тема, как в системе.
    Без этого Windows растягивает меню картинкой — оно получается мыльным."""
    import ctypes
    try:  # Windows 10 1703+: учитываем DPI каждого монитора сами
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass
    try:  # тёмное контекстное меню, если в Windows включена тёмная тема (uxtheme #135/#136)
        ux = ctypes.WinDLL("uxtheme")
        set_mode = ux[135]
        set_mode.argtypes = [ctypes.c_int]
        set_mode(1)  # AllowDark — следовать системной теме
        ux[136]()     # FlushMenuThemes
    except Exception:
        pass


if sys.platform == "win32":
    windows_look()  # до создания окна pystray

import pystray  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

import updater  # noqa: E402
from i18n import t  # noqa: E402


# ---------------------------------------------------------------- автозапуск

def _launch_cmd():
    """Как запускать нас при входе в систему."""
    if sys.platform == "darwin" and os.environ.get("SRPSKI_APP_BUNDLE"):
        return ["/usr/bin/open", "-a", os.environ["SRPSKI_APP_BUNDLE"]]
    py = Path(sys.executable)
    if sys.platform == "win32" and py.name.lower() == "python.exe":
        py = py.with_name("pythonw.exe")  # без окна консоли
    return [str(py), str(HERE / "tray.py")]


if sys.platform == "win32":
    import winreg
    RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

    def autostart_enabled():
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
                winreg.QueryValueEx(k, APP_NAME)
                return True
        except OSError:
            return False

    def set_autostart(on):
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if on:
                cmd = " ".join(f'"{c}"' for c in _launch_cmd())
                winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(k, APP_NAME)
                except OSError:
                    pass

elif sys.platform == "darwin":
    import plistlib
    AGENT = Path.home() / "Library" / "LaunchAgents" / "com.srpskititlovi.server.plist"

    def autostart_enabled():
        return AGENT.exists()

    def set_autostart(on):
        if on:
            AGENT.parent.mkdir(parents=True, exist_ok=True)
            AGENT.write_bytes(plistlib.dumps({
                "Label": "com.srpskititlovi.server",
                "ProgramArguments": _launch_cmd(),
                "RunAtLoad": True,
            }))
        else:
            AGENT.unlink(missing_ok=True)

else:
    def autostart_enabled():
        return False

    def set_autostart(on):
        pass


# ---------------------------------------------------------------- главный поток (Mac)

def _safe(fn, *args):
    try:
        fn(*args)
    except Exception as e:
        print(f"[tray] {getattr(fn, '__name__', fn)}: {e}", flush=True)


if sys.platform == "darwin":
    from PyObjCTools import AppHelper

    def ui(fn, *args):
        """Значок, меню и уведомления трогаем только из главного потока.

        AppKit (macOS 27) иначе роняет процесс SIGTRAP в NSStatusItem.setMenu, а pystray
        зовёт setup, а мы — обновления статуса и меню, из фоновых потоков.
        """
        AppHelper.callAfter(_safe, fn, *args)
else:
    def ui(fn, *args):
        _safe(fn, *args)


# ---------------------------------------------------------------- действия меню

def open_path(path):
    path = str(path)
    if sys.platform == "win32":
        os.startfile(path)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def public_root():
    """Где лежат extension/ и guide.html, которые видит пользователь.

    На Mac программа живёт внутри SrpskiTitlovi.app, а в окне выбора папки Chrome
    внутрь .app не зайти — копируем в ~/Library/Application Support/SrpskiTitlovi.
    """
    if sys.platform != "darwin" or ".app/Contents" not in str(ROOT):
        return ROOT
    import shutil
    dst = server.DATA
    shutil.copytree(ROOT / "extension", dst / "extension", dirs_exist_ok=True)
    shutil.copy2(ROOT / "guide.html", dst / "guide.html")
    return dst


PUBLIC = ROOT  # заменяется в main()


def ensure_dev_shortcut():
    """Запуск из исходников (Windows): ярлык «Srpski titlovi (dev)» в меню «Пуск», чтобы
    поднять программу заново без терминала. Установленная версия ставит свой ярлык сама."""
    try:
        appdata = os.environ.get("APPDATA")
        if not appdata:
            return
        lnk = Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Srpski titlovi (dev).lnk"
        cmd = _launch_cmd()
        ico = server.DATA / "icon.ico"
        if not ico.exists():
            Image.open(ROOT / "extension" / "icons" / "icon128.png").save(
                ico, sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128)])
        q = lambda v: "'" + str(v).replace("'", "''") + "'"  # noqa: E731  строка PowerShell
        script = (f"$s = (New-Object -ComObject WScript.Shell).CreateShortcut({q(lnk)}); "
                  f"$s.TargetPath = {q(cmd[0])}; $s.Arguments = {q(subprocess.list2cmdline(cmd[1:]))}; "
                  f"$s.WorkingDirectory = {q(HERE)}; $s.IconLocation = {q(ico)}; $s.Save()")
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                           capture_output=True, text=True, timeout=30, creationflags=server.NO_WINDOW)
        if r.returncode == 0:
            print(f"[tray] ярлык в меню «Пуск»: {lnk.name}", flush=True)
        else:
            print(f"[tray] ярлык не создан: {r.stderr.strip()[:300]}", flush=True)
    except Exception as e:
        logs.error("ярлык в меню «Пуск»", e)


def open_guide(*_):
    """Страница программы: видео, распознавание, подключение расширения."""
    webbrowser.open(PAGE_URL)


def status_text():
    st = server.model_state["state"]
    if st == "loading":
        return t("loading_model")
    if st == "error":
        return t("model_error")
    if server.paused_all:
        return t("paused_all")
    with server.jobs_lock:
        active = [j for j in server.jobs.values() if j.status in ("downloading", "transcribing")]
        queued = sum(1 for j in server.jobs.values() if j.status in ("queued", "paused"))
    if not active:
        return t("ready") + (t("queued_n", n=queued) if queued else "")
    j = active[0]
    title = (j.title or j.id)[:40]
    what = t("downloading") if j.status == "downloading" else t("transcribing_pct", pct=round(j.progress() * 100))
    return f"{what}: {title}" + (t("plus_queued", n=queued) if queued else "")


def main():
    global PUBLIC
    try:
        PUBLIC = public_root()
    except Exception as e:
        print(f"[tray] не удалось скопировать расширение: {e}", flush=True)
    server.EXT_DIR = PUBLIC / "extension"
    try:
        httpd = server.start(preload=True, after_crash="--after-crash" in sys.argv)
    except OSError:
        # порт занят — значит, уже запущены (второй клик по ярлыку)
        print("[tray] уже запущены (порт занят) — открываю страницу программы", flush=True)
        open_guide()
        sys.exit(EXIT_ALREADY_RUNNING)

    first_run_flag = server.DATA / ".first-run-done"
    if not first_run_flag.exists():
        try:
            set_autostart(True)  # по умолчанию запускаемся вместе с системой
        except Exception as e:
            print(f"[tray] автозапуск не включён: {e}", flush=True)

    icon_path = ROOT / "extension" / "icons" / "icon128.png"
    image = Image.open(icon_path) if icon_path.exists() else Image.new("RGB", (64, 64), "#1a5fb4")

    def toggle_autostart(icon, item):
        set_autostart(not autostart_enabled())

    def open_on_start():
        return bool(upd.settings.get("open_on_start", True))

    def toggle_open_on_start(icon, item):
        upd.settings["open_on_start"] = not open_on_start()
        upd._save_settings()

    def quit_app(icon, item):
        ui(icon.stop)
        httpd.shutdown()
        os._exit(0)  # фоновые потоки (распознавание) не ждём: прогресс уже на диске

    def notify(text):
        # на Windows — настоящее уведомление: оно остаётся в центре уведомлений и при «Не беспокоить»;
        # всплывашка значка трея (pystray) туда не попадает
        if sys.platform == "win32":
            threading.Thread(target=lambda: win_toast(text) or ui(icon.notify, text, "Srpski titlovi"),
                             daemon=True).start()
        else:
            ui(icon.notify, text, "Srpski titlovi")

    def is_busy():
        with server.jobs_lock:
            return any(j.status in ("downloading", "transcribing") for j in server.jobs.values())

    upd = updater.Updater(
        ROOT, server.DATA, server.VERSION,
        notify=notify,
        refresh=lambda: ui(icon.update_menu),
        is_busy=is_busy,
        quit_app=lambda: quit_app(icon, None),
    )

    def remote_shutdown():
        ui(icon.stop)
        httpd.shutdown()
        os._exit(0)

    server.on_shutdown = remote_shutdown

    menu = pystray.Menu(
        pystray.MenuItem(lambda item: status_text(), None, enabled=False),
        pystray.MenuItem(lambda item: f"{server.MODEL_NAME.split('/')[-1]} · {server.DEVICE_INFO}",
                         None, enabled=False),
        pystray.MenuItem(lambda item: t("version", v=server.VERSION), None, enabled=False),
        pystray.MenuItem(t("pause_recognition"), lambda *_: server.set_paused_all(not server.paused_all),
                         checked=lambda item: server.paused_all),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(t("open_page"), open_guide, default=True),
        pystray.MenuItem(t("open_ext_folder"), lambda *_: open_path(PUBLIC / "extension")),
        pystray.MenuItem(t("open_subs_folder"), lambda *_: open_path(server.CACHE)),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(t("autostart"), toggle_autostart,
                         checked=lambda item: autostart_enabled()),
        pystray.MenuItem(t("open_on_start"), toggle_open_on_start,
                         checked=lambda item: open_on_start()),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(lambda item: upd.menu_text(), lambda *_: upd.menu_action()),
        pystray.MenuItem(t("auto_update"), lambda *_: upd.set_auto(not upd.auto),
                         checked=lambda item: upd.auto),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(t("quit"), quit_app),
    )
    icon = pystray.Icon(APP_NAME, image, "Srpski titlovi", menu)

    def with_badge(color):
        """Значок с цветной точкой в углу — видно, что идёт обновление или была ошибка."""
        im = image.convert("RGBA").resize((128, 128))
        d = ImageDraw.Draw(im)
        d.ellipse((72, 72, 126, 126), fill=color, outline="white", width=6)
        return im

    badges = {"downloading": with_badge("#2ec27e"), "installing": with_badge("#2ec27e"),
              "available": with_badge("#f6d32d"), "error": with_badge("#e01b24")}

    def apply_status(title, im):
        icon.title = title
        icon.icon = im
        icon.update_menu()

    def status_updater():
        last = None
        while True:
            try:
                last = update_status(last)
            except Exception as e:
                logs.error("статус в трее", e)
            time.sleep(1)

    def update_status(last):
        text = status_text()
        extra = upd.status_line()
        badge = upd.state if upd.state in badges and not (
            upd.state == "available" and not upd.installed()) else None
        key = (text, extra, badge)
        if key != last:
            title = f"Srpski titlovi — {text}" + (f"\n{extra}" if extra else "")
            ui(apply_status, title[:127], badges[badge] if badge else image)
            last = key
        return last

    def on_ready(icon):
        ui(setattr, icon, "visible", True)
        threading.Thread(target=status_updater, daemon=True).start()
        upd.start()
        prev = upd.updated_from()
        if not first_run_flag.exists():
            first_run_flag.touch()
            notify(t("started"))
            open_guide()
        elif prev or "--just-updated" in sys.argv:  # флаг передаёт установщик после тихого обновления
            notify(t("updated_to", v=server.VERSION))
        elif "--after-crash" in sys.argv:  # флаг передаёт сторож
            notify(t("restarted_after_crash"))
        else:
            if open_on_start():  # обычный запуск (ярлык, вход в систему) — показать страницу
                open_guide()
        print(f"[tray] запущен, версия {server.VERSION}", flush=True)
        if sys.platform == "win32" and not upd.installed():
            threading.Thread(target=ensure_dev_shortcut, daemon=True).start()

    if sys.platform == "darwin":
        # только значок в строке меню, без иконки в Dock
        from AppKit import NSApplication
        NSApplication.sharedApplication().setActivationPolicy_(1)

    icon.run(setup=on_ready)


if __name__ == "__main__":
    main()
