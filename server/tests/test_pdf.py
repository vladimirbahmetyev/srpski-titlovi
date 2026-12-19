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
    assert "Zdravo" in text and "0:00" in text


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
    assert len(pages) >= 5
    assert "Rečenica broj 599" in pages[-1].extract_text()  # последняя реплика на последней странице


def test_filename_is_safe():
    assert export.filename('Ime: "a/b\\c" <x>?') == "Ime a b c x.pdf"
    assert export.filename(None) == "subtitles.pdf"


# ---------------------------------------------------------------- предложения

def seg(a, b, text):
    return {"start": a, "end": b, "text": text}


def test_sentence_split_over_lines_is_joined():
    """Случай из жизни: «…одлука шта ће и како ће да» / «се ради?» — одно предложение."""
    out = export.sentences([
        seg(29, 31, "Како је текао тај процес од оно констатовања,"),
        seg(34, 39, "ми сад имамо проблем, па до тренутка када је донета одлука шта ће и како ће да"),
        seg(40, 41, "се ради?"),
        seg(44, 47, "Инспира је мало сложена структура."),
    ])
    assert [x["start"] for x in out] == [29, 44]
    assert out[0]["text"].endswith("како ће да се ради?")
    assert out[0]["end"] == 41


@pytest.mark.parametrize("end", ["kraj.", "kraj!", "kraj?", "kraj…", "kraj.»", 'kraj."'])
def test_sentence_ends(end):
    out = export.sentences([seg(0, 1, end), seg(1, 2, "dalje")])
    assert [x["text"] for x in out] == [end, "dalje"]


def test_long_pause_starts_new_sentence():
    out = export.sentences([seg(0, 2, "bez tačke"), seg(10, 12, "posle pauze")])
    assert [x["start"] for x in out] == [0, 10]


def test_no_punctuation_is_capped():
    lines = [seg(i * 3, i * 3 + 3, "reč reč reč") for i in range(60)]  # 3 минуты без точек и пауз
    out = export.sentences(lines)
    assert len(out) >= 3
    assert all(x["end"] - x["start"] <= export.MAX_SENTENCE_SEC + 3 for x in out)
    assert " ".join(x["text"] for x in out) == " ".join(l["text"] for l in lines)  # ничего не потеряли


def test_empty_lines_skipped():
    assert export.sentences([seg(0, 1, "  "), seg(1, 2, "tekst.")]) == [seg(1, 2, "tekst.")]


def test_pdf_labels_follow_page_language(api):
    jid = start(api, "Vid00000p03", duration=10)
    wait_status(api, jid, "done")
    en = pdf_text(fetch_pdf_lang(jid, "en"))
    ru = pdf_text(fetch_pdf_lang(jid, "ru"))
    assert "duration" in en and "sentences" in en
    assert "длительность" in ru and "предложений" in ru


def fetch_pdf_lang(jid, lang):
    with urllib.request.urlopen(f"{BASE}/jobs/{jid}/pdf?script=latin&lang={lang}", timeout=30) as r:
        return r.read()
