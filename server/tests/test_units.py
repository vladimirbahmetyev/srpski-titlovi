"""Чистые функции сервера: транслитерация, адреса YouTube, покрытие, нарезка субтитров."""

from types import SimpleNamespace

import pytest

import server
from server import Job, canonical_url, quick_job_id, split_cues, to_script, youtube_id


# ---------------------------------------------------------------- транслитерация

@pytest.mark.parametrize("src, latin", [
    ("Здраво свете", "Zdravo svete"),
    ("Љубав и њива, џеп", "Ljubav i njiva, džep"),
    ("ЉУБАВ", "LjUBAV"),
    ("Ђорђе и Ћирилица", "Đorđe i Ćirilica"),
])
def test_cyrillic_to_latin(src, latin):
    assert to_script(src, "latin") == latin


@pytest.mark.parametrize("src, cyr", [
    ("Zdravo svete", "Здраво свете"),
    ("ljubav, njiva, džep", "љубав, њива, џеп"),
    ("LJUBAV NJIVA", "ЉУБАВ ЊИВА"),
])
def test_latin_to_cyrillic(src, cyr):
    assert to_script(src, "cyrillic") == cyr


def test_original_script_untouched():
    assert to_script("Здраво zdravo", "original") == "Здраво zdravo"


# ---------------------------------------------------------------- адреса YouTube

@pytest.mark.parametrize("url, vid", [
    ("https://www.youtube.com/watch?v=abcDEF12345", "abcDEF12345"),
    ("https://www.youtube.com/watch?v=abcDEF12345&list=PL123&index=4&t=60s", "abcDEF12345"),
    ("https://youtu.be/abcDEF12345?t=10", "abcDEF12345"),
    ("https://www.youtube.com/shorts/abcDEF12345", "abcDEF12345"),
    ("https://www.youtube.com/embed/abcDEF12345?autoplay=1", "abcDEF12345"),
    ("https://m.youtube.com/watch?v=abcDEF12345", "abcDEF12345"),
    ("https://www.youtube.com/@Pojacalo", None),
    ("https://www.youtube.com/playlist?list=PL123", None),
    ("https://example.com/watch?v=abcDEF12345", None),
])
def test_youtube_id(url, vid):
    assert youtube_id(url) == vid


def test_canonical_url_drops_playlist_params():
    url = "https://www.youtube.com/watch?v=abcDEF12345&list=PL123&index=4"
    assert canonical_url(url) == "https://www.youtube.com/watch?v=abcDEF12345"


def test_canonical_url_keeps_other_sites():
    assert canonical_url("https://vimeo.com/123") == "https://vimeo.com/123"


def test_quick_job_id_lowercase():
    assert quick_job_id("https://youtu.be/AbC_dEf-123") == "youtube-abc_def-123"
    assert quick_job_id("https://vimeo.com/123") is None


# ---------------------------------------------------------------- покрытие

def make_job(duration=300.0, focus=0.0):
    j = Job("t", "u", focus)
    j.duration = duration
    return j


def test_mark_merges_touching_intervals():
    j = make_job()
    j.mark(0, 90)
    j.mark(90, 180)
    j.mark(200, 250)
    assert j.covered == [[0, 180], [200, 250]]


def test_next_point_starts_from_focus_then_wraps():
    j = make_job(duration=300, focus=200)
    assert j.next_point() == 200
    j.mark(200, 300)
    assert j.next_point() == 0          # дошли до конца — с начала
    j.mark(0, 200)
    assert j.next_point() is None       # всё распознано


def test_next_point_skips_covered():
    j = make_job(duration=300, focus=50)
    j.mark(0, 120)
    assert j.next_point() == 120


def test_progress():
    j = make_job(duration=200)
    j.mark(0, 50)
    j.mark(100, 150)
    assert j.progress() == 0.5


# ---------------------------------------------------------------- нарезка субтитров

def word(w, a, b):
    return SimpleNamespace(word=w, start=a, end=b)


def test_split_cues_without_words_keeps_segment():
    seg = SimpleNamespace(start=1.0, end=3.0, text=" Zdravo ", words=None)
    assert split_cues(seg, 100) == [{"start": 101.0, "end": 103.0, "text": "Zdravo"}]


def test_split_cues_breaks_long_segment():
    words = [word(f" reč{i}", i * 0.5, i * 0.5 + 0.4) for i in range(40)]   # 20 с речи
    seg = SimpleNamespace(start=0, end=20, text="", words=words)
    cues = split_cues(seg, 0)
    assert len(cues) > 1
    for c in cues:
        assert c["end"] - c["start"] <= server.MAX_CUE_SEC + 0.5
        assert len(c["text"]) <= server.MAX_CUE_CHARS


def test_split_cues_breaks_on_pause():
    words = [word(" Prva", 0, 0.5), word(" rečenica", 0.6, 1.0), word(" posle", 3.0, 3.5)]
    cues = split_cues(SimpleNamespace(start=0, end=4, text="", words=words), 0)
    assert [c["text"] for c in cues] == ["Prva rečenica", "posle"]


# ---------------------------------------------------------------- растянутое слово

def _w(word, start, end):
    return SimpleNamespace(word=word, start=start, end=end)


def test_drop_from_stretched_word_cuts_before_it():
    """Одно слово на 13 с — Whisper пропустил речь: берём текст до него, остальное заново."""
    seg = SimpleNamespace(start=2.0, end=20.0, text=" Što je meni pristaojom", no_speech_prob=0.0,
                          avg_logprob=-0.2, words=[_w(" Što", 2.0, 2.3), _w(" je", 2.4, 2.6),
                                                   _w(" meni", 2.7, 3.0), _w(" pristaojom", 3.2, 16.4)])
    kept, at = server.drop_from_stretched_word(seg)
    assert at == 3.2
    assert kept.text == " Što je meni" and kept.end == 3.0 and len(kept.words) == 3


def test_drop_from_stretched_word_first_word_stretched():
    seg = SimpleNamespace(start=5.0, end=20.0, text=" aaa", no_speech_prob=0.0, avg_logprob=-0.2,
                          words=[_w(" aaa", 5.0, 19.0)])
    assert server.drop_from_stretched_word(seg) == (None, 5.0)


def test_drop_from_stretched_word_keeps_normal_and_chunk_start():
    normal = SimpleNamespace(start=0, end=3, text=" a b", no_speech_prob=0, avg_logprob=0,
                             words=[_w(" a", 0.0, 1.0), _w(" b", 1.1, 3.0)])
    assert server.drop_from_stretched_word(normal) == (normal, None)
    # растянутое слово в самом начале куска не режем — иначе крутились бы на месте
    at_start = SimpleNamespace(start=0, end=9, text=" a", no_speech_prob=0, avg_logprob=0,
                               words=[_w(" a", 0.3, 9.0)])
    assert server.drop_from_stretched_word(at_start) == (at_start, None)
    no_words = SimpleNamespace(start=0, end=30, text=" a", words=None, no_speech_prob=0, avg_logprob=0)
    assert server.drop_from_stretched_word(no_words) == (no_words, None)


# ---------------------------------------------------------------- язык интерфейса

def test_i18n_both_languages_have_same_keys_and_placeholders():
    import re
    import i18n
    for key, langs in i18n.STRINGS.items():
        assert set(langs) == {"ru", "en"}, key
        ph = {lang: sorted(re.findall(r"\{(\w+)\}", s)) for lang, s in langs.items()}
        assert ph["ru"] == ph["en"], key


def test_i18n_english(monkeypatch):
    import i18n
    monkeypatch.setattr(i18n, "LANG", "en")
    assert i18n.t("updated_to", v="1.2.3") == "Srpski titlovi updated to version 1.2.3"
    monkeypatch.setattr(i18n, "LANG", "ru")
    assert i18n.t("updated_to", v="1.2.3") == "Srpski titlovi обновлён до версии 1.2.3"
