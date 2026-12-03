# -*- coding: utf-8 -*-
"""推送前脱敏：文本源码 + PPTX。

用法：
    python tools/desense.py --scan  <path...>          # 只扫描，列残留敏感点
    python tools/desense.py --text  <src> <dst>        # 文本文件脱敏
    python tools/desense.py --pptx  <src> <dst>        # PPTX 脱敏（逐 run 替换，保样式）

规则集中在 TEXT_RULES / SENSITIVE，改这里即可，不要在别的脚本里硬编码真名。
"""
import argparse
import os
import re
import sys

# ── 替换规则：顺序敏感，长串在前 ───────────────────────────────
TEXT_RULES = [
    # 公司 / 品牌
    ("江西仁霸新材料公司", "示例科技有限公司"),
    ("江西仁霸新材料有限公司", "示例科技有限公司"),
    ("江西仁霸新材料", "示例科技有限公司"),
    ("仁霸集团", "示例集团"),
    ("仁霸", "示例科技"),
    ("奥德胜", "示例子公司"),
    # 真实姓名
    ("叶萍Sally", "示例助教"),
    ("叶萍 Sally", "示例助教 TA"),
    ("叶萍", "管理员"),
    ("熊家星", "示例法人"),
    ("Sally Ye", "TA Lead"),
    ("sally0791", "owner01"),
    ("jeff0791", "ops01"),
    ("admin-RB", "sysadmin01"),
    ("Sally", "TA"),
    ("sally", "owner"),
    # 域名 / 路径 / 账号
    ("https://renba.tech", "https://example.com"),
    ("renba.tech", "example.com"),
    ("renba-growth-ops", "classroom-app"),
    ("/opt/renba", "/srv"),
    ("renba_ops_session", "classroom_session"),
    ("renbaops", "appuser"),
    ("aodisheng", "example_sub"),
    ("renba@", "owner@"),
    ("sally@renbagroup.com", "owner@example.com"),
    ("@renbagroup.com", "@example.com"),
    # 凭据
    ("FDE66666666", "CHANGE_ME_BEFORE_USE"),
    ("renba", "example"),
]

# PPT 额外规则：里面是真实排期与署名，源码里的城市名是配置 key，不动
PPT_RULES = [
    ("长沙 11-29 / 合肥 12-05", "示例站 11-29 / 示例站 12-05"),
    ("长沙", "示例站A"),
    ("合肥", "示例站B"),
]

# ── 残留扫描：命中即视为脱敏不通过 ─────────────────────────────
SENSITIVE = [
    ("真实公司名", r"仁霸"),
    ("真实姓名", r"叶萍|熊家星"),
    ("英文姓名", r"\bSally\b|\bsally\b"),
    ("线上域名", r"renba\.tech|renbagroup\.com"),
    ("生产路径", r"/opt/renba"),
    ("部署账号", r"renbaops|sally0791|jeff0791|admin-RB|aodisheng"),
    ("品牌 slug", r"\brenba\b"),
    ("公网 IP", r"\b(?!127\.0\.0\.1)(?!0\.0\.0\.0)(?!192\.168\.)(?:\d{1,3}\.){3}\d{1,3}\b"),
    ("邮箱", r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    ("手机号", r"\b1[3-9]\d{9}\b"),
    ("明文默认密码", r"FDE66666666"),
    ("私钥", r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    ("疑似密钥", r"(?i)\b(api[_-]?key|app[_-]?secret|access[_-]?token)\s*[:=]\s*['\"][A-Za-z0-9_\-]{16,}"),
]

# 这些邮箱属于示例/占位，扫描时放行
EMAIL_ALLOW = ("example.com", "example.org", "test.com", "company.com")


def desense_text(s):
    for old, new in TEXT_RULES:
        if old in s:
            s = s.replace(old, new)
    return s


def scan_text(s, where=""):
    hits = []
    for label, pat in SENSITIVE:
        for m in re.finditer(pat, s):
            frag = m.group(0)
            if label == "邮箱" and any(d in frag for d in EMAIL_ALLOW):
                continue
            line = s.count("\n", 0, m.start()) + 1
            hits.append((where, line, label, frag[:80]))
    return hits


def do_text(src, dst):
    with open(src, encoding="utf-8") as f:
        s = f.read()
    out = desense_text(s)
    os.makedirs(os.path.dirname(os.path.abspath(dst)) or ".", exist_ok=True)
    with open(dst, "w", encoding="utf-8", newline="\n") as f:
        f.write(out)
    print("ok %s -> %s (%d bytes)" % (src, dst, len(out.encode("utf-8"))))


def _fix_paragraph(para, rules=None):
    rules = rules or (TEXT_RULES + PPT_RULES)
    runs = para.runs
    if not runs:
        return False
    full = "".join(r.text for r in runs)
    target = full
    for old, new in rules:
        if old in target:
            target = target.replace(old, new)
    if target == full:
        return False
    if len(runs) == 1:
        runs[0].text = target
        return True
    for r in runs:
        for old, new in rules:
            if old in r.text:
                r.text = r.text.replace(old, new)
    if "".join(r.text for r in runs) != target:
        # 词被拆在多个 run 里：整段重写，保留首 run 的格式
        runs[0].text = target
        for r in runs[1:]:
            r.text = ""
    return True


def _iter_paragraphs(shape):
    if shape.has_text_frame:
        for p in shape.text_frame.paragraphs:
            yield p
    if getattr(shape, "has_table", False) and shape.has_table:
        for row in shape.table.rows:
            for cell in row.cells:
                for p in cell.text_frame.paragraphs:
                    yield p
    if getattr(shape, "has_chart", False) and shape.has_chart:
        try:
            for p in shape.chart.chart_title.text_frame.paragraphs:
                yield p
        except Exception:
            pass


def do_pptx(src, dst):
    from pptx import Presentation

    prs = Presentation(src)
    changed = 0
    for slide in list(prs.slides):
        for shape in slide.shapes:
            for p in _iter_paragraphs(shape):
                if _fix_paragraph(p):
                    changed += 1
        if slide.has_notes_slide:
            for p in slide.notes_slide.notes_text_frame.paragraphs:
                if _fix_paragraph(p):
                    changed += 1
    os.makedirs(os.path.dirname(os.path.abspath(dst)) or ".", exist_ok=True)
    prs.save(dst)
    print("ok %s -> %s (%d 段落改写, %d 页)" % (src, dst, changed, len(prs.slides._sldIdLst)))


def pptx_text(path):
    from pptx import Presentation

    prs = Presentation(path)
    buf = []
    for i, slide in enumerate(prs.slides, 1):
        for shape in slide.shapes:
            for p in _iter_paragraphs(shape):
                buf.append("%d\t%s" % (i, "".join(r.text for r in p.runs)))
        if slide.has_notes_slide:
            for p in slide.notes_slide.notes_text_frame.paragraphs:
                buf.append("%d\t%s" % (i, "".join(r.text for r in p.runs)))
    return "\n".join(buf)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["scan", "text", "pptx"])
    ap.add_argument("paths", nargs="+")
    a = ap.parse_args()

    if a.mode == "text":
        do_text(a.paths[0], a.paths[1])
        return 0
    if a.mode == "pptx":
        do_pptx(a.paths[0], a.paths[1])
        return 0

    total = 0
    for p in a.paths:
        if p.lower().endswith(".pptx"):
            body = pptx_text(p)
        else:
            with open(p, encoding="utf-8", errors="replace") as f:
                body = f.read()
        hits = scan_text(body, p)
        total += len(hits)
        if hits:
            print("\n## %s (%d)" % (p, len(hits)))
            seen = set()
            for where, line, label, frag in hits[:40]:
                key = (label, frag)
                if key in seen:
                    continue
                seen.add(key)
                print("  L%-6d %-12s %s" % (line, label, frag))
    print("\n合计命中 %d 处" % total)
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
