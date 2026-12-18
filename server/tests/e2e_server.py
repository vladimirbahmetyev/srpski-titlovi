"""Подставной сервер для браузерных тестов расширения (tests/e2e).

Настоящий HTTP-сервер на порту расширения (8765), но с подделками вместо YouTube и Whisper
и с временной папкой данных. Засевает видео: одно на паузе без вкладки (как в жизни),
два готовых. Печатает READY, когда готов.

    uv run --with pytest python tests/e2e_server.py [порт]
"""
import json
import os
import sys
import time
from pathlib import Path

os.environ["SUBS_TEST_PORT"] = sys.argv[1] if len(sys.argv) > 1 else "8765"
sys.path.insert(0, str(Path(__file__).resolve().parent))

import conftest  # noqa: E402  (запускает сервер)

server = conftest.server


def seed():
    paused = "youtube-9hujgc-ne2u"
    (server.CACHE / f"{paused}.json").write_text(json.dumps({
        "url": "https://www.youtube.com/watch?v=9HuJgc-NE2U&t=7289s",
        "title": "Самая тяжелая зависимость планеты", "duration": 18625,
        "complete": False, "stopped": False, "covered": [[0, 3200]],
        "segments": [{"start": 1, "end": 2, "text": "Привет"}],
    }, ensure_ascii=False), "utf-8")
    (server.CACHE / "youtube-9HuJgc-NE2U.webm").write_bytes(b"audio")
    for i, title in enumerate(["Slagalica 205. ciklus", "Podcast u pidžamama"]):
        (server.CACHE / f"youtube-done{i}.json").write_text(json.dumps({
            "url": f"https://www.youtube.com/watch?v=done{i}", "title": title, "duration": 600 + i,
            "complete": True, "segments": [],
        }, ensure_ascii=False), "utf-8")
    server.resume_unfinished()


seed()
print(f"READY {server.PORT} {server.DATA}", flush=True)
while True:
    time.sleep(3600)
