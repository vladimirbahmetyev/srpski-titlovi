"""Язык интерфейса (трей, уведомления, ошибки сервера) — по языку системы: ru или en.

Переопределить: SRPSKI_LANG=ru|en. Всё, что не русский, — английский.
"""

import locale
import os
import subprocess
import sys


def _system_lang():
    try:
        if sys.platform == "win32":
            import ctypes
            # язык интерфейса Windows; младшие 10 бит — основной язык (0x19 — русский)
            return "ru" if ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x19 else "en"
        if sys.platform == "darwin":
            out = subprocess.run(["defaults", "read", "-g", "AppleLanguages"],
                                 capture_output=True, text=True, timeout=5).stdout
            # ( "ru-RU", "en-US" ) — берём первый
            first = out.replace("(", "").replace('"', "").split(",")[0].strip()
            return "ru" if first.lower().startswith("ru") else "en"
    except Exception:
        pass
    code = os.environ.get("LANG") or (locale.getlocale()[0] or "")
    return "ru" if code.lower().startswith("ru") else "en"


LANG = os.environ.get("SRPSKI_LANG") or _system_lang()
if LANG not in ("ru", "en"):
    LANG = "en"

STRINGS = {
    # ошибки сервера (их показывает расширение)
    "not_a_video": {
        "ru": "По этому адресу не отдельное видео (канал или плейлист). Откройте само видео.",
        "en": "This address is not a single video (a channel or a playlist). Open the video itself.",
    },
    "live": {"ru": "Прямые трансляции не поддерживаются", "en": "Live streams are not supported"},
    "deleted": {"ru": "удалено", "en": "deleted"},
    "no_job": {"ru": "нет такой задачи", "en": "no such job"},
    "local_missing": {"ru": "файла нет: {path}", "en": "file not found: {path}"},
    "pick_title": {"ru": "Видео для субтитров", "en": "Video for subtitles"},
    "pick_busy": {"ru": "окно выбора файла уже открыто", "en": "the file picker is already open"},
    "mp4_no_url": {"ru": "у видео нет ссылки — скачать его нельзя", "en": "the video has no link to download"},
    "mp4_missing": {"ru": "файла уже нет — его переместили или удалили", "en": "the file is gone: moved or deleted"},
    "pdf_empty": {"ru": "у этого видео пока нет реплик", "en": "this video has no lines yet"},
    "pdf_no_font": {"ru": "не найден шрифт для PDF (Arial или DejaVu Sans)",
                    "en": "no font for the PDF (Arial or DejaVu Sans)"},
    "pdf_duration": {"ru": "длительность {d}", "en": "duration {d}"},
    "pdf_lines": {"ru": "предложений: {n}", "en": "{n} sentences"},
    "pdf_partial": {"ru": "распознано {pct}%", "en": "{pct}% recognized"},
    "crashed_job": {"ru": "программа падала на этом видео — удалите его и выберите заново",
                    "en": "the app crashed on this video — delete it and pick it again"},
    "json_only": {"ru": "нужен Content-Type: application/json", "en": "Content-Type: application/json required"},
    "no_ffmpeg": {"ru": "Не найден ffmpeg (pip install imageio-ffmpeg)",
                  "en": "ffmpeg not found (pip install imageio-ffmpeg)"},

    # трей: статус
    "loading_model": {"ru": "Загружаю модель… (в первый раз скачивается ~3 ГБ)",
                      "en": "Loading the model… (~3 GB download the first time)"},
    "model_error": {"ru": "Ошибка модели — см. server.log", "en": "Model error — see server.log"},
    "paused_all": {"ru": "Распознавание на паузе", "en": "Recognition paused"},
    "ready": {"ru": "Готов к работе", "en": "Ready"},
    "queued_n": {"ru": " · в очереди {n}", "en": " · {n} queued"},
    "downloading": {"ru": "скачиваю", "en": "downloading"},
    "transcribing_pct": {"ru": "распознаю {pct}%", "en": "recognizing {pct}%"},
    "plus_queued": {"ru": " (+{n} в очереди)", "en": " (+{n} queued)"},

    # трей: меню
    "version": {"ru": "Версия {v}", "en": "Version {v}"},
    "pause_recognition": {"ru": "Пауза распознавания", "en": "Pause recognition"},
    "open_page": {"ru": "Открыть Srpski titlovi", "en": "Open Srpski titlovi"},
    "open_on_start": {"ru": "Открывать страницу при запуске", "en": "Open the page at startup"},
    "open_ext_folder": {"ru": "Открыть папку расширения", "en": "Open the extension folder"},
    "open_subs_folder": {"ru": "Открыть папку с субтитрами", "en": "Open the subtitles folder"},
    "autostart": {"ru": "Запускать при входе в систему", "en": "Start at login"},
    "auto_update": {"ru": "Обновлять автоматически", "en": "Update automatically"},
    "quit": {"ru": "Выход", "en": "Quit"},

    # уведомления
    "started": {"ru": "Сервер субтитров запущен. Осталось подключить расширение к Chrome.",
                "en": "The subtitle server is running. Now connect the extension to Chrome."},
    "updated_to": {"ru": "Srpski titlovi обновлён до версии {v}", "en": "Srpski titlovi updated to version {v}"},
    "restarted_after_crash": {"ru": "Сервер субтитров упал и перезапущен. Подробности — в server.log",
                              "en": "The subtitle server crashed and was restarted. Details are in server.log"},
    "crash_loop": {"ru": "Сервер субтитров падает снова и снова, перезапуск остановлен.\n\nЖурнал: {log}",
                   "en": "The subtitle server keeps crashing, so it is no longer restarted.\n\nLog: {log}"},

    # обновления
    "upd_from_source": {"ru": "Есть версия {v} — запуск из исходников, обновите через git",
                        "en": "Version {v} is out — running from source, update with git"},
    "upd_downloading": {"ru": "Скачиваю обновление {v}…{pct}", "en": "Downloading update {v}…{pct}"},
    "upd_error_retry": {"ru": "Ошибка обновления — повторить", "en": "Update failed — retry"},
    "check_error_retry": {"ru": "Ошибка проверки — повторить", "en": "Check failed — retry"},
    "upd_checking": {"ru": "Проверяю обновления…", "en": "Checking for updates…"},
    "upd_to": {"ru": "Обновить до {v}", "en": "Update to {v}"},
    "upd_installing": {"ru": "Устанавливаю {v}, программа перезапустится…",
                       "en": "Installing {v}, the app will restart…"},
    "upd_check": {"ru": "Проверить и обновить", "en": "Check and update"},
    "upd_status_error": {"ru": "обновление: {e}", "en": "update: {e}"},
    "upd_where_menu": {"ru": "«Обновить» в меню значка", "en": "\"Update\" in the icon menu"},
    "upd_where_git": {"ru": "программа запущена из исходников — обновите через git pull",
                      "en": "the app runs from source — update with git pull"},
    "upd_available": {"ru": "Доступна версия {v} — {where}.", "en": "Version {v} is available — {where}."},
    "upd_latest": {"ru": "У вас последняя версия ({v}).", "en": "You have the latest version ({v})."},
    "upd_private_hint": {"ru": " Репозиторий приватный?", "en": " Is the repository private?"},
    "upd_check_failed": {"ru": "Не удалось проверить обновления: {e}.{hint}",
                         "en": "Could not check for updates: {e}.{hint}"},
    "upd_only_installed": {"ru": "Обновление ставится только в установленную программу "
                                 "(сейчас она запущена из исходников).",
                           "en": "Updates install only into the installed app "
                                 "(it is running from source now)."},
    "upd_bad_checksum": {"ru": "контрольная сумма не совпала — файл повреждён или подменён",
                         "en": "checksum mismatch — the file is damaged or tampered with"},
    "upd_installing_restart": {"ru": "Обновляюсь до {v}, программа перезапустится сама.",
                               "en": "Updating to {v}, the app will restart by itself."},
    "upd_failed": {"ru": "Не удалось обновиться: {e}", "en": "Update failed: {e}"},
}


def t(key, lang=None, **kw):
    """Строка на языке системы; lang="ru"|"en" — на выбранном (страница программы)."""
    s = STRINGS[key][lang if lang in ("ru", "en") else LANG]
    return s.format(**kw) if kw else s
