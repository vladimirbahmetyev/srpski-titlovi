"""Субтитры видео в PDF: название, ссылка, длительность и реплики с таймингами.

Шрифт — системный, с латиницей (č ć đ š ž) и кириллицей: Arial на Windows и Mac, DejaVu на Linux.
"""

import sys
import time
from pathlib import Path

from fpdf import FPDF
from fpdf.enums import XPos, YPos

from i18n import t

FONTS = {
    "win32": [(r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\arialbd.ttf")],
    "darwin": [("/System/Library/Fonts/Supplemental/Arial.ttf",
                "/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
               ("/Library/Fonts/Arial Unicode.ttf", "/Library/Fonts/Arial Unicode.ttf")],
    "linux": [("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
               "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
              ("/usr/share/fonts/TTF/DejaVuSans.ttf", "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf")],
}


def find_font():
    for regular, bold in FONTS.get(sys.platform, FONTS["linux"]):
        if Path(regular).exists():
            return regular, bold if Path(bold).exists() else regular
    raise RuntimeError(t("pdf_no_font"))


SENTENCE_END = (".", "!", "?", "…")
CLOSERS = "\"'»“”’)]"
MAX_SENTENCE_SEC = 60    # без знаков препинания предложение не тянем дольше минуты…
MAX_SENTENCE_CHARS = 600  # …и длиннее абзаца — иначе тайминги перестают помогать
PAUSE_SEC = 4.0           # пауза дольше — новое предложение, даже без точки


def sentences(segs):
    """Строки субтитров -> предложения: строки подряд склеиваем, пока предложение не кончится.

    Субтитры режутся по паузам и длине строки, поэтому одно предложение часто разбито на
    несколько таймингов («…шта ће и како ће да» / «се ради?»). В PDF это читается рвано.
    У склеенного предложения — время его первой строки.
    """
    out, cur = [], None
    for s in segs:
        text = " ".join((s.get("text") or "").split())
        if not text:
            continue
        if cur is not None and (s.get("start") or 0) - (cur["end"] or 0) > PAUSE_SEC:
            out.append(cur)
            cur = None
        if cur is None:
            cur = {"start": s.get("start"), "end": s.get("end"), "text": text}
        else:
            cur["text"] += " " + text
            cur["end"] = s.get("end")
        ended = cur["text"].rstrip(CLOSERS).endswith(SENTENCE_END)
        too_long = ((cur["end"] or 0) - (cur["start"] or 0) >= MAX_SENTENCE_SEC
                    or len(cur["text"]) >= MAX_SENTENCE_CHARS)
        if ended or too_long:
            out.append(cur)
            cur = None
    if cur is not None:
        out.append(cur)
    return out


def fmt_time(sec):
    sec = int(sec or 0)
    h, m, s = sec // 3600, sec % 3600 // 60, sec % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


class _Doc(FPDF):
    def footer(self):
        self.set_y(-12)
        self.set_font("body", size=8)
        self.set_text_color(140)
        self.cell(0, 6, f"Srpski titlovi · {self.page_no()}/{{nb}}", align="C")


def make_pdf(data, lang=None):
    """data: title, url, duration, complete, progress, segments [{start, end, text}] -> bytes.
    lang — язык подписей (как на странице программы), иначе язык системы."""
    regular, bold = find_font()
    pdf = _Doc(format="A4")
    pdf.set_margins(16, 16, 16)
    pdf.set_auto_page_break(True, margin=18)
    pdf.add_font("body", style="", fname=regular)
    pdf.add_font("body", style="b", fname=bold)
    pdf.set_title(data.get("title") or "Srpski titlovi")
    pdf.set_creator("Srpski titlovi")
    pdf.add_page()

    pdf.set_font("body", style="b", size=16)
    pdf.set_text_color(30)
    pdf.multi_cell(0, 8, data.get("title") or data.get("id") or "", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    if data.get("url"):
        pdf.set_font("body", size=9)
        pdf.set_text_color(26, 95, 180)
        pdf.multi_cell(0, 5, data["url"], link=data["url"], new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    segs = sentences(data.get("segments") or [])
    facts = [t("pdf_duration", lang, d=fmt_time(data.get("duration"))), t("pdf_lines", lang, n=len(segs)),
             time.strftime("%d.%m.%Y")]
    if not data.get("complete"):
        facts.insert(2, t("pdf_partial", lang, pct=round((data.get("progress") or 0) * 100)))
    pdf.set_font("body", size=9)
    pdf.set_text_color(110)
    pdf.cell(0, 6, " · ".join(facts), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(3)
    pdf.set_draw_color(220)
    pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
    pdf.ln(4)

    ts_w, line_h = 18, 5.6
    text_w = pdf.w - pdf.l_margin - pdf.r_margin - ts_w
    for s in segs:
        text = s["text"]
        pdf.set_font("body", size=10.5)
        lines = len(pdf.multi_cell(text_w, line_h, text, dry_run=True, output="LINES"))
        # реплику не разрываем между страницами вместе с её временем
        if pdf.will_page_break(lines * line_h + 1.5):
            pdf.add_page()
        y = pdf.get_y()
        pdf.set_font("body", size=9)
        pdf.set_text_color(130)
        pdf.cell(ts_w, line_h, fmt_time(s.get("start")), link=_at(data.get("url"), s.get("start")))
        pdf.set_xy(pdf.l_margin + ts_w, y)
        pdf.set_font("body", size=10.5)
        pdf.set_text_color(30)
        pdf.multi_cell(text_w, line_h, text, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.ln(2.2)
    return bytes(pdf.output())


def _at(url, start):
    """Ссылка на это место видео (YouTube: &t=123s)."""
    if not url or "youtube.com/watch" not in url:
        return ""
    return f"{url}&t={int(start or 0)}s"


def filename(title, ext=".pdf"):
    keep = "".join(c if c.isalnum() or c in " -_.,()" else " " for c in (title or "subtitles"))
    return (" ".join(keep.split())[:120] or "subtitles") + ext


def _srt_time(sec):
    ms = int(round((sec or 0) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def make_srt(segs):
    """Строки субтитров (как на экране, не склеенные в предложения) -> текст SRT."""
    out, n = [], 0
    for s in segs:
        text = " ".join((s.get("text") or "").split())
        if not text:
            continue
        start = s.get("start") or 0
        end = max(s.get("end") or 0, start + 0.5)  # нулевая длительность плееры не показывают
        n += 1
        out.append(f"{n}\n{_srt_time(start)} --> {_srt_time(end)}\n{text}\n")
    return "\n".join(out)
