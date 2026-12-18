"""Автообновление: раз в сутки смотрим releases/latest.json в репозитории,
скачиваем установщик своей платформы, сверяем SHA-256 и ставим.

latest.json пишут скрипты release-windows.ps1 / release-mac.sh:
  {"windows": {"version": "0.3.4", "url": "...exe", "sha256": "...", "size": 123},
   "mac":     {"version": "0.3.4", "url": "...dmg", "sha256": "...", "size": 123}}

Адрес можно переопределить переменной SUBS_UPDATE_URL (например, для теста).
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

MANIFEST_URL = os.environ.get(
    "SUBS_UPDATE_URL",
    "https://raw.githubusercontent.com/vladimirbahmetyev/srpski-titlovi/main/releases/latest.json",
)
CHECK_EVERY = 24 * 3600      # автопроверка раз в сутки
TICK = 600                   # как часто просыпаемся проверить, не пора ли
PLATFORM = {"win32": "windows", "darwin": "mac"}.get(sys.platform)
UA = {"User-Agent": "SrpskiTitlovi-Updater", "Cache-Control": "no-cache"}


def parse_version(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v))[:3])


class Updater:
    def __init__(self, root, data_dir, current_version, *, notify, refresh, is_busy, quit_app):
        self.root = Path(root)
        self.data = Path(data_dir)
        self.current = current_version
        self.notify = notify          # (text) -> всплывающее уведомление
        self.refresh = refresh        # () -> перерисовать меню
        self.is_busy = is_busy        # () -> True, пока идёт распознавание
        self.quit_app = quit_app      # () -> выйти из программы
        self.state = "idle"           # idle|checking|latest|available|downloading|installing|error
        self.latest = None            # запись для нашей платформы из latest.json
        self.error = None
        self.progress = None          # 0..1 во время скачивания
        self.lock = threading.Lock()
        self.settings_path = self.data / "settings.json"
        self.settings = self._load_settings()

    # ------------------------------------------------------------ настройки
    def _load_settings(self):
        try:
            return {"auto_update": True, "last_check": 0,
                    **json.loads(self.settings_path.read_text("utf-8"))}
        except (OSError, ValueError):
            return {"auto_update": True, "last_check": 0}

    def _save_settings(self):
        try:
            self.settings_path.write_text(json.dumps(self.settings), "utf-8")
        except OSError:
            pass

    def updated_from(self):
        """Версия, с которой программа обновилась с прошлого запуска (иначе None).

        Запоминаем версию каждого запуска: выросла — значит, обновление поставилось
        (из трея, автоматически или установщиком вручную) — повод сказать об этом.
        """
        prev = self.settings.get("last_version")
        if prev != self.current:
            self.settings["last_version"] = self.current
            self._save_settings()
        if prev and parse_version(self.current) > parse_version(prev):
            return prev
        return None

    @property
    def auto(self):
        return bool(self.settings.get("auto_update", True))

    def set_auto(self, on):
        self.settings["auto_update"] = bool(on)
        self._save_settings()

    def installed(self):
        """Обновлять можно только установленную программу, не запуск из исходников."""
        if sys.platform == "win32":
            return (self.root / "unins000.exe").exists()
        if sys.platform == "darwin":
            return bool(os.environ.get("SRPSKI_APP_BUNDLE"))
        return False

    # ------------------------------------------------------------ меню
    def busy(self):
        return self.state in ("checking", "downloading", "installing")

    def menu_text(self):
        v = self.latest and self.latest.get("version")
        if self.state == "available" and not self.installed():
            return f"Есть версия {v} — запуск из исходников, обновите через git"
        if self.state == "downloading":
            pct = f" {round((self.progress or 0) * 100)}%" if self.progress is not None else ""
            return f"Скачиваю обновление {v}…{pct}"
        if self.state == "error":
            return f"Ошибка обновления — повторить" if self.latest else "Ошибка проверки — повторить"
        return {
            "checking": "Проверяю обновления…",
            "available": f"Обновить до {v}",
            "installing": f"Устанавливаю {v}, программа перезапустится…",
        }.get(self.state, "Проверить и обновить")

    def status_line(self):
        """Строка для подсказки значка; None — когда сказать нечего."""
        if self.state in ("downloading", "installing", "available", "checking"):
            return self.menu_text()
        if self.state == "error":
            return f"обновление: {self.error}"
        return None

    def menu_action(self):
        print(f"[update] клик в меню, состояние {self.state}", flush=True)
        if self.busy():
            return
        if self.latest and self.state in ("available", "error"):
            threading.Thread(target=self.install, daemon=True).start()
        else:
            threading.Thread(target=self.check_and_install, daemon=True).start()

    def check_and_install(self):
        """Кнопка «Проверить и обновить»: нашли новую версию — сразу ставим."""
        self.check(manual=True, quiet_found=self.installed())
        if self.state == "available" and self.installed():
            self.install()

    # ------------------------------------------------------------ проверка
    def check(self, manual=False, quiet_found=False):
        if not PLATFORM:
            return
        with self.lock:
            if self.state in ("checking", "downloading", "installing"):
                return
            self.state = "checking"
        self.refresh()
        try:
            req = urllib.request.Request(f"{MANIFEST_URL}?t={int(time.time())}", headers=UA)
            with urllib.request.urlopen(req, timeout=20) as r:
                manifest = json.loads(r.read().decode("utf-8"))
            entry = manifest.get(PLATFORM)
            self.settings["last_check"] = time.time()
            self._save_settings()
            if entry and parse_version(entry["version"]) > parse_version(self.current):
                self.latest = entry
                self.state = "available"
                if (manual and not quiet_found) or (not manual and not self.auto):
                    where = ("«Обновить» в меню значка" if self.installed()
                             else "программа запущена из исходников — обновите через git pull")
                    self.notify(f"Доступна версия {entry['version']} — {where}.")
            else:
                self.state = "latest"
                if manual:
                    self.notify(f"У вас последняя версия ({self.current}).")
        except Exception as e:
            self.state = "error"
            self.error = str(e)
            print(f"[update] проверка не удалась: {e}", flush=True)
            if manual:
                hint = " Репозиторий приватный?" if "404" in str(e) else ""
                self.notify(f"Не удалось проверить обновления: {e}.{hint}")
        self.refresh()

    # ------------------------------------------------------------ установка
    def install(self):
        entry = self.latest
        if not entry or self.state not in ("available", "error"):
            return
        if not self.installed():
            self.notify("Обновление ставится только в установленную программу "
                        "(сейчас она запущена из исходников).")
            return
        self.state = "downloading"
        self.progress = 0.0 if entry.get("size") else None
        self.refresh()
        try:
            dst = self.data / "updates" / Path(entry["url"].split("?")[0]).name
            dst.parent.mkdir(parents=True, exist_ok=True)
            h = hashlib.sha256()
            req = urllib.request.Request(entry["url"], headers=UA)
            got = 0
            with urllib.request.urlopen(req, timeout=60) as r, open(dst, "wb") as f:
                total = int(r.headers.get("Content-Length") or entry.get("size") or 0)
                while chunk := r.read(1 << 18):
                    h.update(chunk)
                    f.write(chunk)
                    got += len(chunk)
                    if total:
                        self.progress = min(got / total, 1.0)
            if entry.get("sha256") and h.hexdigest() != entry["sha256"].lower():
                dst.unlink(missing_ok=True)
                raise ValueError("контрольная сумма не совпала — файл повреждён или подменён")
            self.state = "installing"
            self.progress = None
            self.refresh()
            print(f"[update] ставлю {entry['version']} из {dst}", flush=True)
            self.notify(f"Обновляюсь до {entry['version']}, программа перезапустится сама.")
            time.sleep(2)
            self._launch_installer(dst)
            self.quit_app()
        except Exception as e:
            self.state = "error"
            self.error = str(e)
            self.progress = None
            print(f"[update] не удалось обновиться: {e}", flush=True)
            self.notify(f"Не удалось обновиться: {e}")
            self.refresh()

    def _launch_installer(self, path):
        if sys.platform == "win32":
            # /SILENT — без вопросов, но с окном прогресса; после установки он запустит нас снова
            flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
            subprocess.Popen([str(path), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
                              f"/LOG={self.data / 'update.log'}"],
                             creationflags=flags, close_fds=True)
        elif sys.platform == "darwin":
            bundle = os.environ["SRPSKI_APP_BUNDLE"]
            script = self.data / "updates" / "install.sh"
            script.write_text(f'''#!/bin/bash
# ждём, пока старая версия выйдет, подменяем .app из .dmg и запускаем
sleep 3
MNT=$(mktemp -d)
hdiutil attach -nobrowse -quiet -mountpoint "$MNT" "{path}" || exit 1
NEW="$(ls -d "$MNT"/*.app | head -1)"
rm -rf "{bundle}.new"
ditto "$NEW" "{bundle}.new" && rm -rf "{bundle}" && mv "{bundle}.new" "{bundle}"
hdiutil detach -quiet "$MNT"
open "{bundle}"
''', "utf-8")
            subprocess.Popen(["/bin/bash", str(script)], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # ------------------------------------------------------------ фон
    def start(self):
        def loop():
            time.sleep(60)  # дать программе спокойно запуститься
            while True:
                if self.auto and time.time() - self.settings.get("last_check", 0) > CHECK_EVERY:
                    self.check()
                # ставим, только когда ничего не распознаётся
                if self.auto and self.state == "available" and self.installed() and not self.is_busy():
                    self.install()
                time.sleep(TICK)
        threading.Thread(target=loop, daemon=True).start()
