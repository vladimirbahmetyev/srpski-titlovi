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


def make_pdf(data):
    """data: title, url, duration, complete, progress, segments [{start, end, text}] -> bytes."""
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
    segs = data.get("segments") or []
    facts = [t("pdf_duration", d=fmt_time(data.get("duration"))), t("pdf_lines", n=len(segs)),
             time.strftime("%d.%m.%Y")]
    if not data.get("complete"):
        facts.insert(2, t("pdf_partial", pct=round((data.get("progress") or 0) * 100)))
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
        text = (s.get("text") or "").strip()
        if not text:
            continue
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
        pdf.ln(1.5)
    return bytes(pdf.output())


def _at(url, start):
    """Ссылка на это место видео (YouTube: &t=123s)."""
    if not url or "youtube.com/watch" not in url:
        return ""
    return f"{url}&t={int(start or 0)}s"


def filename(title):
    keep = "".join(c if c.isalnum() or c in " -_.,()" else " " for c in (title or "subtitles"))
    return (" ".join(keep.split())[:120] or "subtitles") + ".pdf"
