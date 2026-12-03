# -*- coding: utf-8 -*-
"""助教工作台 PPT 生成器｜视觉规范对齐《江西仁霸-叶萍Sally-实例分享》"""
from pptx import Presentation
from pptx.util import Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE
from pptx.oxml.ns import qn
import copy

W, H = 960, 540

C = dict(
    bg="FFFCF8", card="FFFFFF", border="F2E6DC",
    ink="2B2B3C", body="5E6273", muted="8E92A2", faint="B7BAC6",
    pink="E85D87", purple="7B68CC", teal="1FA998", blue="3D8FE0",
    lav="EEEAFB", mint="E4F6F3", bluebg="E8F1FC", pinkbg="FDE7EE",
)
FONT = "Microsoft YaHei"
MONO = "Consolas"


def rgb(h):
    return RGBColor.from_string(str(h).lstrip("#").upper())


def _ea(run, font):
    """让中文也用指定字体（python-pptx 只设 latin）"""
    rPr = run._r.get_or_add_rPr()
    ea = rPr.find(qn("a:ea"))
    if ea is None:
        ea = rPr.makeelement(qn("a:ea"), {})
        rPr.append(ea)
    ea.set("typeface", font)


def tb(s, x, y, w, h, text, size=11, color=None, bold=False, font=FONT,
       align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, spacing=1.25, space_after=0):
    box = s.shapes.add_textbox(Pt(x), Pt(y), Pt(w), Pt(h))
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = 0
    tf.margin_right = 0
    tf.margin_top = 0
    tf.margin_bottom = 0
    tf.vertical_anchor = anchor
    lines = text.split("\n")
    for i, ln in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.line_spacing = spacing
        p.space_after = Pt(space_after)
        r = p.add_run()
        r.text = ln
        r.font.size = Pt(size)
        r.font.bold = bold
        r.font.name = font
        r.font.color.rgb = rgb(color or C["ink"])
        _ea(r, font)
    return box


def rect(s, x, y, w, h, fill=None, line=None, radius=None, lw=0.75, dash=None):
    shape_t = MSO_SHAPE.ROUNDED_RECTANGLE if radius is not None else MSO_SHAPE.RECTANGLE
    sp = s.shapes.add_shape(shape_t, Pt(x), Pt(y), Pt(w), Pt(h))
    if radius is not None:
        try:
            sp.adjustments[0] = radius
        except Exception:
            pass
    if fill:
        sp.fill.solid()
        sp.fill.fore_color.rgb = rgb(fill)
    else:
        sp.fill.background()
    if line:
        sp.line.color.rgb = rgb(line)
        sp.line.width = Pt(lw)
        if dash:
            from pptx.enum.dml import MSO_LINE_DASH_STYLE
            sp.line.dash_style = MSO_LINE_DASH_STYLE.DASH
    else:
        sp.line.fill.background()
    sp.shadow.inherit = False
    sp.text_frame.word_wrap = True
    return sp


def circle(s, cx, cy, d, fill):
    sp = s.shapes.add_shape(MSO_SHAPE.OVAL, Pt(cx - d / 2), Pt(cy - d / 2), Pt(d), Pt(d))
    sp.fill.solid()
    sp.fill.fore_color.rgb = rgb(fill)
    sp.line.fill.background()
    sp.shadow.inherit = False
    return sp


def base(prs, accent="pink", deco=None):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    rect(s, 0, 0, W, H, fill=C["bg"])
    # 右上角弧形装饰
    big = s.shapes.add_shape(MSO_SHAPE.OVAL, Pt(831.6), Pt(-75.6), Pt(187.2), Pt(187.2))
    big.fill.solid()
    big.fill.fore_color.rgb = rgb(deco or C["pinkbg"])
    big.line.fill.background()
    big.shadow.inherit = False
    circle(s, 802.8 + 5.7, 68.4 + 5.7, 11.5, C[accent])
    circle(s, 824.4 + 2.5, 51.8 + 2.5, 5.0, C[accent])
    circle(s, 903.6 + 3.6, 73.4 + 3.6, 7.2, C[accent])
    return s


def header(s, crumb="《江西仁霸新材料公司-叶萍Sally-助教工作台》", right="助教工作台 · 2026.12"):
    circle(s, 41 + 3.6, 23.4 + 3.6, 7.2, C["pink"])
    tb(s, 54, 17.3, 604.8, 18.7, crumb, 8.5, C["muted"])
    tb(s, 764.8, 17.3, 153.2, 18.7, right, 8.0, C["faint"], align=PP_ALIGN.RIGHT)


def section(s, num, title, sub="", accent="pink", bg=None):
    fill = bg or (C["pinkbg"] if accent == "pink" else C["lav"] if accent == "purple"
                  else C["mint"] if accent == "teal" else C["bluebg"])
    pill = rect(s, 39.6, 46.1, 59, 24.5, fill=fill, radius=0.5)
    tf = pill.text_frame
    tf.margin_left = 0; tf.margin_right = 0; tf.margin_top = 0; tf.margin_bottom = 0
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    p = tf.paragraphs[0]; p.alignment = PP_ALIGN.CENTER
    r = p.add_run(); r.text = num
    r.font.size = Pt(11.5); r.font.bold = True; r.font.color.rgb = rgb(C[accent]); r.font.name = FONT
    _ea(r, FONT)
    tb(s, 113.8, 39.6, 760, 30, title, 22, C["ink"], bold=True)
    if sub:
        tb(s, 115.2, 76, 780, 18, sub, 10.5, C["muted"])
    rect(s, 41, 100.8, 59, 3.2, fill=C[accent])


def footer(s, page):
    tb(s, 44.6, 508, 520, 16, "叶萍 Sally ｜ 产品运营 / 数字化负责人", 8, C["faint"])
    tb(s, 880, 508, 36, 16, str(page).zfill(2), 8, C["faint"], font=MONO, align=PP_ALIGN.RIGHT)


def takeaway(s, text, accent="lav", bar="purple"):
    rect(s, 44.6, 430, 870.8, 40, fill=C[accent], radius=0.5)
    circle(s, 66 + 4, 450, 8, C[bar])
    tb(s, 82, 430, 820, 40, text, 10.5, C["ink"], bold=True, anchor=MSO_ANCHOR.MIDDLE)


def card(s, x, y, w, h, fill=C["card"]):
    return rect(s, x, y, w, h, fill=fill, line=C["border"], radius=0.06)


def stat(s, x, y, num, unit, label, accent="pink", w=216, numsize=26):
    tb(s, x, y, w, 30, num, numsize, C[accent], bold=True)
    tb(s, x + 1, y + numsize + 14, w, 34, unit + "\n" + label, 9.2, C["muted"], spacing=1.5)
