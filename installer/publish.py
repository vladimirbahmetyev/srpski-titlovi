"""Выложить собранный установщик: releases/ + запись в latest.json + версия в README.

    python installer/publish.py mac     dist/SrpskiTitlovi.dmg
    python installer/publish.py windows dist/SrpskiTitlovi-Setup.exe

Используется в GitHub Actions (.github/workflows/release.yml). Коммит и push делает вызывающий.
"""
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGETS = {  # платформа -> (имя файла в releases/, маркер в README)
    "mac": ("SrpskiTitlovi.dmg", "mac"),
    "windows": ("SrpskiTitlovi-Setup.exe", "win"),
}


def repo_url():
    if os.environ.get("GITHUB_REPOSITORY"):
        return f"https://github.com/{os.environ['GITHUB_REPOSITORY']}"
    url = subprocess.check_output(["git", "remote", "get-url", "origin"], cwd=ROOT, text=True).strip()
    url = re.sub(r"\.git$", "", url)
    return re.sub(r"^git@github\.com:", "https://github.com/", url)


def built_version():
    """Версия, из которой собран установщик: manifest.json того коммита, что запустил сборку.

    Публикация идёт поверх свежего main, а там может быть уже более новая версия
    (запушили, пока шла сборка). Брать версию из рабочей копии нельзя: старый
    установщик попал бы в latest.json под новым номером, и программы обновлялись бы по кругу.
    """
    sha = os.environ.get("GITHUB_SHA")
    if not sha:
        return None
    have = subprocess.run(["git", "cat-file", "-e", f"{sha}^{{commit}}"], cwd=ROOT,
                          capture_output=True).returncode == 0
    if not have:  # в CI checkout неглубокий — докачиваем один коммит
        subprocess.run(["git", "fetch", "-q", "--depth=1", "origin", sha], cwd=ROOT, check=True)
    text = subprocess.check_output(["git", "show", f"{sha}:extension/manifest.json"], cwd=ROOT, text=True)
    return json.loads(text)["version"]


def main(platform, src):
    name, marker = TARGETS[platform]
    version = json.loads((ROOT / "extension/manifest.json").read_text("utf-8"))["version"]
    built = built_version()
    if built and built != version:
        print(f"{platform}: собрано из {built}, а в main уже {version} — не выкладываю, "
              f"установщик {version} соберёт свой запуск")
        return
    today = str(datetime.date.today())

    dst = ROOT / "releases" / name
    dst.parent.mkdir(exist_ok=True)
    shutil.copyfile(src, dst)

    readme = ROOT / "README.md"
    text = readme.read_text("utf-8")
    text = re.sub(rf"<!--{marker}-->.*?<!--/{marker}-->",
                  f"<!--{marker}-->{version} · {today}<!--/{marker}-->", text)
    readme.write_text(text, "utf-8")

    path = ROOT / "releases/latest.json"
    latest = json.loads(path.read_text("utf-8")) if path.exists() else {}
    latest[platform] = {
        "version": version,
        "url": f"{repo_url()}/raw/main/releases/{name}",
        "sha256": hashlib.sha256(dst.read_bytes()).hexdigest(),
        "size": dst.stat().st_size,
        "date": today,
    }
    path.write_text(json.dumps(latest, indent=2) + "\n", "utf-8")
    print(f"{platform}: releases/{name} ({version})")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
