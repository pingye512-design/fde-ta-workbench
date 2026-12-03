# -*- coding: utf-8 -*-
"""修复第 18/19/20 页配图：清掉错位图与越界图，按画布安全区重排。"""
import os, sys, io

sys.path.insert(0, r"C:\Users\24477\AccioWork\2026-11-17-14-41-10-675-b5bf00c8\_work")
from pptx import Presentation
from pptx.util import Pt
from PIL import Image
from deck_lib import C, tb

W_DIR = r"C:\Users\24477\AccioWork\2026-11-17-14-41-10-675-b5bf00c8\_work"
SHOTS = os.path.join(W_DIR, "ui_shots")
TMP = os.path.join(W_DIR, "_ppt_img")
PPT = r"H:\Renba\WorkBuddy\projects\org-account-center\江西仁霸-叶萍Sally-助教工作台.pptx"
os.makedirs(TMP, exist_ok=True)


def crop(src, box, name):
    im = Image.open(os.path.join(SHOTS, src)).convert("RGB")
    p = os.path.join(TMP, name)
    im.crop(box).save(p, quality=92)
    return p


def rm_pictures(slide):
    n = 0
    for sh in list(slide.shapes):
        if sh.shape_type == 13:
            sh._element.getparent().remove(sh._element)
            n += 1
    return n


def fit(path, maxw, maxh):
    iw, ih = Image.open(path).size
    w, h = maxw, maxw * ih / iw
    if h > maxh:
        h, w = maxh, maxh * iw / ih
    return w, h


prs = Presentation(PPT)

# ---------- 第 18 页（索引 17）界面即产出 ----------
s = prs.slides[17]
k = rm_pictures(s)
for sh in list(s.shapes):
    if sh.has_text_frame and sh.text_frame.text.strip()[:1] in ("①", "②", "③", "④"):
        sh._element.getparent().remove(sh._element)
print("[18] 移除旧图", k)

TOP, BOT, COLW = 122, 390, 276
cols = [44.6, 336.6, 628.6]
items = [
    (crop("ui-01-workbench.png", (0, 0, 1440, 1090), "f1.jpg"), "① 助教总览：场次 / 名册 / 资料 / 二维码"),
    (crop("ui-05-agenda-modal.png", (330, 40, 1120, 1030), "f2.jpg"), "② 登录即弹：今日进程时间轴"),
    (crop("ui-09-schedule-star.png", (140, 380, 1300, 1160), "f3.jpg"), "③ 课程表：参加过的那场标 ★"),
]
for i, (p, cap) in enumerate(items):
    w, h = fit(p, COLW, BOT - TOP)
    x = cols[i] + (COLW - w) / 2
    s.shapes.add_picture(p, Pt(x), Pt(BOT - h), Pt(w), Pt(h))
    tb(s, cols[i], 396, COLW, 14, cap, 8.6, C["muted"])
    print("[18] 贴图", os.path.basename(p), "%.0fx%.0f" % (w, h))

# ---------- 第 19 页（索引 18）登录先看进程 ----------
s = prs.slides[18]
k = rm_pictures(s)
p4 = crop("ui-06-chat.png", (1082, 458, 1440, 962), "f4.jpg")
w, h = fit(p4, 320, 298)
x = 596 + (320 - w) / 2
s.shapes.add_picture(p4, Pt(x), Pt(122), Pt(w), Pt(h))
print("[19] 移除旧图", k, "重贴对话窗 %.0fx%.0f @%.0f" % (w, h, x))

# ---------- 第 20 页（索引 19）技术与安全：清掉误贴的越界图 ----------
s = prs.slides[19]
print("[20] 移除越界图", rm_pictures(s))

prs.save(PPT)
print("saved slides", len(prs.slides))

