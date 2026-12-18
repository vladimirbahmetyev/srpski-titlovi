"""Поведение сервера через HTTP: распознавание, удаление, стоп, пауза, приоритет, перезапуск."""

import json
import time

import server
from conftest import running


def start(api, vid, duration=30.0, start_at=0, **body):
    url = api.videos.add(vid, duration)
    code, data = api.post("/jobs", {"url": url, "start": start_at, **body})
    assert code == 200, data
    return data["id"]


def wait_status(api, jid, *statuses, timeout=10):
    return api.wait_for(lambda: api.status(jid) in statuses, timeout,
                        what=f"{jid} → {statuses}")


def cache_files(jid):
    return sorted(f.name for f in server.CACHE.iterdir() if f.name.lower().startswith(jid + "."))


# ---------------------------------------------------------------- базовое

def test_health(api):
    code, h = api.get("/health")
    assert code == 200 and h["ok"] is True
    assert h["version"] == server.VERSION
    assert h["paused_all"] is False


def test_post_requires_json_content_type(api):
    """Защита от чужих сайтов: без application/json POST не принимается."""
    for path in ("/jobs", "/pause_all", "/jobs/x/delete", "/shutdown"):
        code, _ = api.post(path, {}, content_type="text/plain")
        assert code == 415, path


def test_unknown_job_404(api):
    assert api.get("/jobs/youtube-nope")[0] == 404


def test_playlist_rejected(api):
    code, data = api.post("/jobs", {"url": "https://www.youtube.com/@Pojacalo"})
    assert code == 400
    assert "плейлист" in data["error"]


def test_full_recognition(api):
    jid = start(api, "Vid00000001", duration=200)
    wait_status(api, jid, "done")
    code, data = api.get(f"/jobs/{jid}?from=0&script=latin")
    assert data["progress"] == 1.0
    assert data["total"] == len(data["segments"]) > 0
    assert data["segments"][0]["text"].startswith("Zdravo")
    starts = [s["start"] for s in data["segments"]]
    assert starts == sorted(starts)
    # кириллица — по запросу, тот же текст
    cyr = api.get(f"/jobs/{jid}?from=0&script=cyrillic")[1]["segments"][0]["text"]
    assert cyr.startswith("Здраво")
    # from= отдаёт только новое
    assert api.get(f"/jobs/{jid}?from={data['total']}")[1]["segments"] == []
    # аудио после готовности удаляется, субтитры остаются
    assert cache_files(jid) == [f"{jid}.json"]


def test_done_video_served_from_cache_without_network(api):
    jid = start(api, "Vid00000002", duration=20)
    wait_status(api, jid, "done")
    with server.jobs_lock:
        server.jobs.clear()               # как после перезапуска
    api.videos.durations.clear()           # «сети нет»: job_id_for упадёт, если его позовут
    code, data = api.post("/jobs", {"url": "https://youtu.be/Vid00000002"})
    assert code == 200 and data["status"] == "done"


def test_starts_from_focus(api):
    api.model.delay = 0.02
    jid = start(api, "Vid00000003", duration=400, start_at=300)
    api.wait_for(lambda: api.get(f"/jobs/{jid}")[1]["total"] > 0, what="первые субтитры")
    first = api.get(f"/jobs/{jid}")[1]["segments"][0]["start"]
    assert first >= 300


def test_jobs_list_order_active_first(api):
    done_id = start(api, "Vid00000004", duration=10)
    wait_status(api, done_id, "done")
    api.model.delay = 0.05
    active_id = start(api, "Vid00000005", duration=600)
    wait_status(api, active_id, "transcribing")
    ids = [j["id"] for j in api.get("/jobs")[1]["jobs"]]
    assert ids.index(active_id) < ids.index(done_id)


# ---------------------------------------------------------------- удаление

def test_delete_done_video(api):
    jid = start(api, "Vid00000010", duration=20)
    wait_status(api, jid, "done")
    assert api.post(f"/jobs/{jid}/delete")[0] == 200
    assert cache_files(jid) == []
    assert jid not in [j["id"] for j in api.get("/jobs")[1]["jobs"]]
    code, data = api.get(f"/jobs/{jid}")
    assert code == 410 and data["error"] == "удалено"   # вкладка не поставит его заново


def test_delete_paused_video_after_restart(api):
    """Случай из жизни: видео на паузе (вкладку закрыли), сервер перезапускали — «удалить»
    должно стереть и субтитры, и аудио с id в другом регистре, и убрать видео из списка."""
    jid = "youtube-9hujgc-ne2u"
    (server.CACHE / f"{jid}.json").write_text(json.dumps({
        "url": "https://www.youtube.com/watch?v=9HuJgc-NE2U", "title": "Русское видео",
        "duration": 18625, "complete": False, "stopped": False,
        "covered": [[0, 3200]], "segments": [{"start": 1, "end": 2, "text": "Привет"}],
    }), "utf-8")
    (server.CACHE / "youtube-9HuJgc-NE2U.webm").write_bytes(b"audio")
    server.resume_unfinished()
    listed = {j["id"]: j for j in api.get("/jobs")[1]["jobs"]}
    assert listed[jid]["status"] == "paused" and listed[jid]["watched"] is False

    assert api.post(f"/jobs/{jid}/delete")[0] == 200
    assert cache_files(jid) == []
    assert jid not in [j["id"] for j in api.get("/jobs")[1]["jobs"]]
    assert api.get(f"/jobs/{jid}")[0] == 410


def test_delete_during_transcription(api):
    api.model.delay = 0.05
    jid = start(api, "Vid00000011", duration=600)
    wait_status(api, jid, "transcribing")
    assert api.post(f"/jobs/{jid}/delete")[0] == 200
    api.wait_for(lambda: running["n"] == 0, what="распознавание прервано")
    assert cache_files(jid) == []          # прогресс не дописался после удаления
    assert api.get(f"/jobs/{jid}")[0] == 410


def test_delete_during_download(api):
    api.videos.download_delay = 0.5
    jid = start(api, "Vid00000012", duration=60)
    wait_status(api, jid, "downloading")
    api.post(f"/jobs/{jid}/delete")
    api.wait_for(lambda: running["n"] == 0, what="скачивание прервано")
    assert cache_files(jid) == []


def test_reselect_after_delete_starts_over(api):
    jid = start(api, "Vid00000013", duration=20)
    wait_status(api, jid, "done")
    api.post(f"/jobs/{jid}/delete")
    code, data = api.post("/jobs", {"url": "https://youtu.be/Vid00000013"})
    assert code == 200 and data["status"] != "done"
    wait_status(api, jid, "done")


# ---------------------------------------------------------------- стоп / продолжить

def test_stop_keeps_progress_and_resume_continues(api):
    api.model.delay = 0.03
    jid = start(api, "Vid00000020", duration=600)
    api.wait_for(lambda: api.get(f"/jobs/{jid}")[1]["progress"] > 0, what="прогресс")
    code, summary = api.post(f"/jobs/{jid}/stop")
    assert code == 200
    wait_status(api, jid, "stopped")
    saved = json.loads((server.CACHE / f"{jid}.json").read_text("utf-8"))
    assert saved["stopped"] is True and saved["covered"]
    before = api.get(f"/jobs/{jid}")[1]["progress"]

    api.model.delay = 0.0
    api.post("/jobs", {"url": "https://youtu.be/Vid00000020", "background": True})
    wait_status(api, jid, "done")
    assert api.get(f"/jobs/{jid}")[1]["progress"] == 1.0 >= before
    assert api.videos.downloads.count("Vid00000020") == 2


def test_stop_unknown_404(api):
    assert api.post("/jobs/youtube-nope/stop")[0] == 404


# ---------------------------------------------------------------- приоритет и пауза

def test_new_video_preempts_current(api):
    api.model.delay = 0.03
    a = start(api, "VidA0000001", duration=600)
    wait_status(api, a, "transcribing")
    b = start(api, "VidB0000001", duration=20)
    wait_status(api, a, "paused")
    wait_status(api, b, "transcribing", "done")
    wait_status(api, b, "done")
    api.model.delay = 0.0
    wait_status(api, a, "done", timeout=20)          # прежнее продолжилось само


def test_detach_pauses_when_tab_closed(api):
    api.model.delay = 0.03
    jid = start(api, "Vid00000030", duration=600)
    wait_status(api, jid, "transcribing")
    api.post(f"/jobs/{jid}/detach")
    api.wait_for(lambda: server.jobs[jid].status == "paused", what="пауза")
    listed = {j["id"]: j for j in api.get("/jobs")[1]["jobs"]}
    assert listed[jid]["reason"] == "no_viewer"
    # вкладку открыли снова — опрос продолжает распознавание
    api.get(f"/jobs/{jid}")
    wait_status(api, jid, "transcribing", "done")


def test_detach_ignored_for_background_job(api):
    api.model.delay = 0.03
    jid = start(api, "Vid00000031", duration=600, background=True)
    wait_status(api, jid, "transcribing")
    api.post(f"/jobs/{jid}/detach")
    time.sleep(0.3)
    assert server.jobs[jid].status == "transcribing"


def test_pause_all(api):
    api.model.delay = 0.03
    jid = start(api, "Vid00000040", duration=600)
    wait_status(api, jid, "transcribing")
    assert api.post("/pause_all", {"paused": True}) == (200, {"paused_all": True})
    api.wait_for(lambda: server.jobs[jid].status == "paused", what="общая пауза")
    assert api.get("/health")[1]["paused_all"] is True
    assert api.get(f"/jobs/{jid}")[1]["reason"] == "all"
    api.post("/pause_all", {"paused": False})
    wait_status(api, jid, "transcribing", "done")


# ---------------------------------------------------------------- перезапуск

def test_resume_unfinished_after_restart(api):
    jid = "youtube-vid00000050"
    (server.CACHE / f"{jid}.json").write_text(json.dumps({
        "url": "https://www.youtube.com/watch?v=Vid00000050", "title": "Полвидео",
        "duration": 100, "complete": False, "covered": [[0, 50]],
        "segments": [{"start": 1, "end": 2, "text": "Zdravo"}],
    }), "utf-8")
    api.videos.add("Vid00000050", 100)
    server.resume_unfinished()
    job = server.jobs[jid]
    assert job.status == "paused" and job.progress() == 0.5
    assert not job.watched()                       # без вкладки не распознаём
    api.get(f"/jobs/{jid}")                        # вкладку открыли
    wait_status(api, jid, "done")
    assert api.get(f"/jobs/{jid}")[1]["segments"][0]["text"] == "Zdravo"


def test_stopped_and_complete_not_resumed(api):
    for name, extra in (("stopped", {"stopped": True, "complete": False}), ("done", {"complete": True})):
        (server.CACHE / f"youtube-{name}.json").write_text(json.dumps(
            {"url": f"https://youtu.be/{name}", "duration": 10, "covered": [], "segments": [], **extra}),
            "utf-8")
    server.resume_unfinished()
    assert "youtube-stopped" not in server.jobs and "youtube-done" not in server.jobs
    statuses = {j["id"]: j["status"] for j in api.get("/jobs")[1]["jobs"]}
    assert statuses == {"youtube-stopped": "stopped", "youtube-done": "done"}


# ---------------------------------------------------------------- пропуски и «распознать заново»

def test_stretched_word_is_retranscribed(api, monkeypatch):
    """Whisper растянул слово на 15 с (речь пропала) — это место распознаётся заново."""
    from types import SimpleNamespace as NS
    pieces = []

    def transcribe(audio, language):
        length = len(audio) / server.SR
        pieces.append(round(length))
        if len(pieces) == 1:
            yield NS(start=0.0, end=25.0, text=" jedan dva", no_speech_prob=0.0, avg_logprob=-0.1,
                     words=[NS(word=" jedan", start=0.5, end=1.0), NS(word=" dva", start=10.0, end=25.0)])
        else:
            yield NS(start=0.0, end=length, text=" ponovo", words=None, no_speech_prob=0.0,
                     avg_logprob=-0.1)

    monkeypatch.setattr(api.model, "transcribe", transcribe)
    jid = start(api, "VidStretch01", duration=30)
    wait_status(api, jid, "done")
    texts = [s["text"] for s in api.get(f"/jobs/{jid}")[1]["segments"]]
    assert pieces == [30, 20]            # второй кусок — с 10 с, где начиналось растянутое слово
    assert texts == ["jedan", "ponovo"]  # «dva» на 15 с выброшено


def test_redo_done_video_starts_over(api):
    jid = start(api, "VidRedo00001", duration=20)
    wait_status(api, jid, "done")
    first = api.get(f"/jobs/{jid}")[1]["epoch"]
    code, data = api.post(f"/jobs/{jid}/redo")
    assert code == 200 and data["id"] == jid and data["status"] != "done"
    wait_status(api, jid, "done")
    again = api.get(f"/jobs/{jid}")[1]
    assert again["epoch"] != first             # вкладка перекачает субтитры с начала
    assert again["total"] > 0 and cache_files(jid)
    assert api.videos.downloads.count("VidRedo00001") == 2


def test_redo_during_transcription_keeps_new_files(api):
    """Прежний проход, уходя, стирает файлы видео — он не должен стереть уже новые."""
    api.model.delay = 0.02
    jid = start(api, "VidRedo00002", duration=120)
    wait_status(api, jid, "transcribing")
    assert api.post(f"/jobs/{jid}/redo")[0] == 200
    api.model.delay = 0.0
    wait_status(api, jid, "done")
    assert f"{jid}.json" in cache_files(jid)
    assert api.get(f"/jobs/{jid}")[1]["progress"] == 1.0


def test_redo_from_disk_after_restart(api):
    """Видео есть только на диске (сервер перезапускали) — «заново» берёт адрес оттуда."""
    jid = "youtube-vidredo00003"
    api.videos.add("VidRedo00003", 20)
    (server.CACHE / f"{jid}.json").write_text(json.dumps({
        "url": "https://www.youtube.com/watch?v=VidRedo00003", "title": "x", "duration": 20,
        "complete": True, "segments": [{"start": 1, "end": 2, "text": "staro"}],
    }), "utf-8")
    assert api.post(f"/jobs/{jid}/redo")[0] == 200
    wait_status(api, jid, "done")
    assert "staro" not in [s["text"] for s in api.get(f"/jobs/{jid}")[1]["segments"]]


def test_redo_unknown_404(api):
    assert api.post("/jobs/youtube-nope/redo")[0] == 404


def test_gap_is_filled_with_short_pieces(api, monkeypatch):
    """Whisper на длинном куске пропустил реплики 5–30 с — пустоту распознаём кусками по 15 с;
    «Hvala vam.» в тишине (галлюцинация) отбрасываем."""
    from types import SimpleNamespace as NS
    pieces = []

    def seg(a, b, text):
        return NS(start=a, end=b, text=text, words=None, no_speech_prob=0.0, avg_logprob=-0.1)

    def transcribe(audio, language):
        length = round(len(audio) / server.SR)
        pieces.append(length)
        if length > server.GAP_PIECE:       # основной кусок: дыра между 5 и 30 с
            yield seg(0.0, 5.0, " početak")
            yield seg(30.0, 40.0, " kraj")
        elif len(pieces) == 2:              # 5–20 с: реплика
            yield seg(1.0, 4.0, " izgubljena replika")
        else:                               # 20–30 с: тишина, Whisper «слышит» спасибо
            yield seg(0.0, 2.0, " Hvala vam.")

    monkeypatch.setattr(api.model, "transcribe", transcribe)
    jid = start(api, "VidGap000001", duration=40)
    wait_status(api, jid, "done")
    segs = api.get(f"/jobs/{jid}")[1]["segments"]
    assert pieces == [40, 15, 10]
    assert sorted((s["start"], s["text"]) for s in segs) == [
        (0.0, "početak"), (6.0, "izgubljena replika"), (30.0, "kraj")]


def test_redo_starts_from_given_position(api):
    """«Заново» с середины видео: сначала распознаётся то, что смотрят сейчас."""
    jid = start(api, "VidRedo00004", duration=300)
    wait_status(api, jid, "done")
    api.model.delay = 0.02
    assert api.post(f"/jobs/{jid}/redo", {"start": 200})[0] == 200
    first = api.wait_for(lambda: api.get(f"/jobs/{jid}")[1].get("segments"), what="первые строки")
    assert first[0]["start"] >= 200
