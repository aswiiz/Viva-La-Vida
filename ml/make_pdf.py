"""Build SIGNS.pdf (every sign image + its meaning) from translator/static/translator/js/signs.js.   python ml/make_pdf.py"""
import json, re, textwrap
from pathlib import Path
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.colors import HexColor, white
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth

ROOT = Path(__file__).resolve().parent.parent
txt = (ROOT / "translator/static/translator/js/signs.js").read_text(encoding="utf-8")
signs = json.loads(re.search(r"export const SIGNS = (\[.*?\]);\nexport", txt, re.S).group(1))
IMGDIR = ROOT / "translator/static/translator/img/signs"
CUSTOM = {"d", "m", "n", "p", "s", "t", "x"}
CAT = {"Emergency": "#e5484d", "Assistance": "#f5a524", "Everyday": "#3b82f6", "Basic Needs": "#10b981", "Navigation": "#8b5cf6"}
W, H = A4; M = 12 * mm; COLS, ROWS = 3, 4; GAP = 4 * mm
CW = (W - 2 * M - (COLS - 1) * GAP) / COLS; TOP = H - 30 * mm; BOT = 16 * mm; CH = (TOP - BOT - (ROWS - 1) * GAP) / ROWS

def wrap(c, s, font, size, width):
    words, line, out = s.split(), "", []
    for w in words:
        t = (line + " " + w).strip()
        if stringWidth(t, font, size) <= width: line = t
        else: out.append(line); line = w
    return out + [line]

c = canvas.Canvas(str(ROOT.parent / "SIGNS.pdf"), pagesize=A4); c.setTitle("viva la vida - A-Z signs and meanings"); c.setAuthor("viva la vida")
def header(page):
    c.setFillColor(HexColor("#111827")); c.setFont("Helvetica-Bold", 20); c.drawString(M, H - 16 * mm, "viva la vida - A-Z signs & meanings")
    c.setFont("Helvetica", 9); c.setFillColor(HexColor("#6b7280"))
    c.drawString(M, H - 22 * mm, "Hold a sign steady for 1.5 s and its phrase is added to your sentence.  * = custom gesture (not the ASL letter).")
    c.setStrokeColor(HexColor("#e5e7eb")); c.line(M, H - 25 * mm, W - M, H - 25 * mm)
    c.setFont("Helvetica", 8); c.drawRightString(W - M, 8 * mm, f"Page {page}")
page = 1; header(page)
for i, s in enumerate(signs):
    k = i % (COLS * ROWS)
    if i and k == 0: c.showPage(); page += 1; header(page)
    x = M + (k % COLS) * (CW + GAP); y = TOP - (k // COLS) * (CH + GAP) - CH
    c.setFillColor(white); c.setStrokeColor(HexColor("#d1d5db")); c.roundRect(x, y, CW, CH, 3 * mm, fill=1, stroke=1)
    tile = 30 * mm; tx, ty = x + 3 * mm, y + CH - tile - 3 * mm
    c.setFillColor(HexColor("#1f2937")); c.roundRect(tx, ty, tile, tile, 3 * mm, fill=1, stroke=0)
    c.drawImage(ImageReader(str(IMGDIR / s["img"])), tx + 2 * mm, ty + 2 * mm, tile - 4 * mm, tile - 4 * mm, mask="auto")
    letter = s["id"].upper() + ("*" if s["id"] in CUSTOM else "")
    c.setFillColor(HexColor("#111827")); c.setFont("Helvetica-Bold", 30); c.drawString(tx + tile + 4 * mm, ty + tile - 11 * mm, letter)
    c.setFont("Helvetica", 8.5); c.setFillColor(HexColor("#4b5563"))
    nm = s["n"] if s["id"] in CUSTOM else s["n"].replace("Letter ", "ASL letter ")
    c.drawString(tx + tile + 4 * mm, ty + tile - 17 * mm, nm)
    col = HexColor(CAT.get(s["c"], "#6b7280")); lw = stringWidth(s["c"], "Helvetica-Bold", 7.5) + 5 * mm
    c.setFillColor(col); c.roundRect(x + 3 * mm, y + 3 * mm, lw, 5 * mm, 2.5 * mm, fill=1, stroke=0)
    c.setFillColor(white); c.setFont("Helvetica-Bold", 7.5); c.drawString(x + 5.5 * mm, y + 4.7 * mm, s["c"])
    c.setFillColor(HexColor("#111827")); c.setFont("Helvetica-Bold", 11.5); yy = ty - 6 * mm
    for ln in wrap(c, s["m"], "Helvetica-Bold", 11.5, CW - 6 * mm): c.drawString(x + 3 * mm, yy, ln); yy -= 5 * mm
    c.setFillColor(HexColor("#6b7280")); c.setFont("Helvetica", 8)
    for ln in wrap(c, "How: " + s["how"], "Helvetica", 8, CW - 6 * mm)[:3]: c.drawString(x + 3 * mm, yy - 1 * mm, ln); yy -= 3.8 * mm
c.setFont("Helvetica-Oblique", 7.5); c.setFillColor(HexColor("#6b7280"))
c.drawString(M, 12 * mm, "J and Z are motion letters in ASL; the camera reads only their static handshape. S needs both hands visible.")
c.save(); print("wrote SIGNS.pdf", page, "pages")
