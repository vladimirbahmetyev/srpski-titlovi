#!/usr/bin/env python3
"""Нужно ли собрать Mac-установщик локально, потому что GitHub его не выпустил.

Смотрит origin/main: версию в extension/manifest.json и версию Mac в releases/latest.json.
Если выпущена старая, ищет запуски Release для этой версии и печатает решение
последней строкой:
  OK     — Mac-установщик этой версии уже выложен
  WAIT   — сборка на GitHub идёт или только что запушено: подождать
  BUILD  — сборка Mac упала / отменилась / не запустилась: собрать локально
Код выхода: 0 — OK, 10 — WAIT, 20 — BUILD, 1 — не удалось проверить.
"""
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request

REPO_DIR = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                          check=True).stdout.strip()
NO_RUN_GRACE = dt.timedelta(minutes=15)  # столько ждём, пока GitHub создаст запуск


def git(*args):
    return subprocess.run(["git", "-C", REPO_DIR, *args], capture_output=True, text=True, check=True).stdout


def vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v))


def repo_slug():
    url = git("remote", "get-url", "origin").strip()
    m = re.search(r"github\.com[:/](.+?)(?:\.git)?$", url)
    return m.group(1)


def api(path):
    # gh — с авторизацией (лимиты выше); иначе публичный API (60 запросов в час)
    if shutil.which("gh"):
        r = subprocess.run(["gh", "api", path], capture_output=True, text=True)
        if r.returncode == 0:
            return json.loads(r.stdout)
    req = urllib.request.Request(f"https://api.github.com/{path}",
                                 headers={"Accept": "application/vnd.github+json", "User-Agent": "release-check"})
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode())


def decide(word, code, why):
    print(why)
    print(word)
    sys.exit(code)


def main():
    git("fetch", "-q", "origin", "main")
    version = json.loads(git("show", "origin/main:extension/manifest.json"))["version"]
    latest = json.loads(git("show", "origin/main:releases/latest.json"))
    published = latest.get("mac", {}).get("version", "0")
    print(f"main: {version}, Mac published: {published}, Windows published: "
          f"{latest.get('windows', {}).get('version', '-')}")
    if vtuple(published) >= vtuple(version):
        decide("OK", 0, "Mac installer for this version is already published.")

    # коммит, где manifest получил эту версию: запуски до него — про старые версии
    bump = None
    for line in git("log", "--format=%H %cI", "origin/main", "--", "extension/manifest.json").splitlines():
        sha, when = line.split()
        if json.loads(git("show", f"{sha}:extension/manifest.json"))["version"] != version:
            break
        bump = (sha, dt.datetime.fromisoformat(when))
    since = bump[1] if bump else dt.datetime.now(dt.timezone.utc)

    slug = repo_slug()
    try:
        runs = api(f"repos/{slug}/actions/workflows/release.yml/runs?branch=main&per_page=20")["workflow_runs"]
    except Exception as e:  # noqa: BLE001
        print(f"GitHub API unavailable: {e}")
        sys.exit(1)
    runs = [r for r in runs
            if dt.datetime.fromisoformat(r["created_at"].replace("Z", "+00:00")) >= since - dt.timedelta(minutes=1)]

    if any(r["status"] != "completed" for r in runs):
        decide("WAIT", 10, "A Release run for this version is still running on GitHub.")
    if not runs:
        age = dt.datetime.now(dt.timezone.utc) - since
        if age < NO_RUN_GRACE:
            decide("WAIT", 10, f"Version pushed {int(age.total_seconds() // 60)} min ago, no Release run yet.")
        decide("BUILD", 20, f"No Release run for {version} in {int(age.total_seconds() // 60)} min: "
                            "GitHub did not start the build.")

    run = runs[0]  # самый свежий
    jobs = api(f"repos/{slug}/actions/runs/{run['id']}/jobs")["jobs"]
    mac = [j for j in jobs if "mac" in j["name"].lower()]
    states = ", ".join(f"{j['name']}={j['conclusion']}" for j in jobs)
    print(f"Latest Release run {run['html_url']}: {run['conclusion']} ({states})")
    if mac and all(j["conclusion"] == "skipped" for j in mac):
        decide("OK", 0, "The Mac build was skipped on purpose (platforms input); nothing to do.")
    if not mac or any(j["conclusion"] in ("failure", "cancelled", "timed_out") for j in mac) \
            or run["conclusion"] in ("failure", "cancelled", "timed_out"):
        decide("BUILD", 20, "The Mac build for this version did not get published on GitHub.")
    decide("WAIT", 10, "The run finished but latest.json is not updated yet; check again in a few minutes.")


if __name__ == "__main__":
    main()
