"""Субтитры в PDF: латиница и кириллица, готовое и недораспознанное видео, ошибки."""

import json
import urllib.error
import urllib.request
from urllib.parse import unquote

import pytest

import export
import server
from conftest import BASE
from test_api import start, wait_status


def fetch_pdf(jid, script="latin"):
    try:
        with urllib.request.urlopen(f"{BASE}/jobs/{jid}/pdf?script={script}", timeout=30) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def pdf_text(body):
    """Текст страниц PDF (fpdf2 пишет шрифт подмножеством — достаём через pypdf, если есть)."""
    pypdf = pytest.importorskip("pypdf")
    import io
    return "\n".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(body)).pages)


def test_pdf_of_done_video(api):
    jid = start(api, "Vid00000p01", duration=20)
    wait_status(api, jid, "done")
    code, headers, body = fetch_pdf(jid)
    assert code == 200 and headers["Content-Type"] == "application/pdf"
    assert body.startswith(b"%PDF")
    assert "Видео Vid00000p01" in unquote(headers["Content-Disposition"])
    text = pdf_text(body)
    assert "Zdravo" in text and "0:05" in text  # FakeModel: реплика каждые 5 с


def test_pdf_script_choice(api):
    """Кириллица и латиница — из одного и того же распознанного текста."""
    jid = start(api, "Vid00000p02", duration=10)
    wait_status(api, jid, "done")
    lat = pdf_text(fetch_pdf(jid, "latin")[2])
    cyr = pdf_text(fetch_pdf(jid, "cyrillic")[2])
    assert "Zdravo" in lat and "Здраво" not in lat
    assert "Здраво" in cyr and "Zdravo" not in cyr


def test_pdf_from_disk_after_restart(api):
    """Видео не в памяти (сервер перезапускали) — PDF собирается из сохранённого файла."""
    jid = "youtube-diskonly01"
    (server.CACHE / f"{jid}.json").write_text(json.dumps({
        "url": "https://www.youtube.com/watch?v=diskonly01", "title": "Sa diska", "duration": 3700,
        "complete": False, "covered": [[0, 1850]],
        "segments": [{"start": 3605, "end": 3607, "text": "kasnije"}, {"start": 1, "end": 2, "text": "prvo"}],
    }), "utf-8")
    code, _, body = fetch_pdf(jid)
    assert code == 200
    text = pdf_text(body)
    assert text.index("prvo") < text.index("kasnije")  # по времени, а не по порядку в файле
    assert "1:00:05" in text and "50%" in text          # часы в тайминге, «распознано 50%»


def test_pdf_errors(api):
    assert fetch_pdf("youtube-nope")[0] == 404
    jid = "youtube-emptyvid1"
    (server.CACHE / f"{jid}.json").write_text(json.dumps({
        "url": "https://www.youtube.com/watch?v=emptyvid1", "title": "Prazno", "duration": 60,
        "complete": False, "covered": [], "segments": []}), "utf-8")
    code, _, body = fetch_pdf(jid)
    assert code == 409 and "реплик" in json.loads(body)["error"]


def test_long_transcript_paginates():
    segs = [{"start": i * 4.0, "end": i * 4.0 + 3, "text": f"Rečenica broj {i} " + "č ć đ š ž " * (i % 7)}
            for i in range(600)]
    body = export.make_pdf({"title": "Dugačko", "url": "https://www.youtube.com/watch?v=x", "duration": 2400,
                            "complete": True, "segments": segs})
    pypdf = pytest.importorskip("pypdf")
    import io
    pages = pypdf.PdfReader(io.BytesIO(body)).pages
    assert len(pages) >= 10
    assert "Rečenica broj 599" in pages[-1].extract_text()  # последняя реплика на последней странице


def test_filename_is_safe():
    assert export.filename('Ime: "a/b\\c" <x>?') == "Ime a b c x.pdf"
    assert export.filename(None) == "subtitles.pdf"
