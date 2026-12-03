# -*- coding: utf-8 -*-
"""推送前脱敏：文本源码 + PPTX。

规则不写在代码里（避免工具本身成为泄露源），放在 `tools/desense.map.txt`：
    scope|old|new
    both|真实公司名|示例科技有限公司
    ppt |真实排期|示例站 11-29
scope: text / ppt / both。`tools/desense.map.txt` 已被 .gitignore 忽略；
首次使用把 `desense.map.example.txt` 复制成 `desense.map.txt` 再填你的替换表。

用法：
    python tools/desense.py scan  <path...>        # 扫描（有命中退出码 1）
    python tools/desense.py text  <src> <dst>      # 文本脱敏
    python tools/desense.py pptx  <src> <dst>      # PPTX 脱敏（逐 run 替换，保样式）
"""
import argparse
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MAP_FILE = os.path.join(HERE, "desense.map.txt")
MAP_EXAMPLE = os.path.join(HERE, "desense.map.example.txt")

# 结构性敏感特征：与具体公司无关，可直接内置
SENSITIVE = [
    ("公网 IP", r"\b(?!127\.0\.0\.1)(?!0\.0\.0\.0)(?!192\.168\.)(?!10\.)(?:\d{1,3}\.){3}\d{1,3}\b"),
    ("邮箱", r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    ("手机号", r"(?<!\d)1[3-9]\d{9}(?!\d)"),
    ("私钥", r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    ("疑似密钥", r"(?i)\b(api[_-]?key|app[_-]?secret|access[_-]?token)\s*[:=]\s*['\"][A-Za-z0-9_\-]{16,}"),
]
EMAIL_ALLOW = ("example.com", "example.org", "example.tld", "company.com")


def load_rules(path=MAP_FILE):
    """返回 (text_rules, ppt_rules)，各为 [(old, new)]，长串在前。"""
    if not os.path.exists(path):
        return [], []
    text_rules, ppt_rules = [], []
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.rstrip("\n")
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            parts = line.split("|")
            if len(parts) < 3:
                continue
            scope, old, new = parts[0].strip().lower(), parts[1], "|".join(parts[2:])
            if not old:
                continue
            if scope == "text":
                text_rules.append((old, new))
            elif scope == "ppt":
                ppt_rules.append((old, new))
            else:
                text_rules.append((old, new))
                ppt_rules.append((old, new))
    key = lambda p: -len(p[0])  # noqa: E731  长串先替换
    return sorted(text_rules, key=key), sorted(ppt_rules, key=key)


def _apply(s, rules):
    for old, new in rules:
        if old in s:
            s = s.replace(old, new)
    return s


def scan_text(s, where="", rules=None):
    """命中 = 规则表原词仍在文本里，或命中结构性敏感特征。"""
    hits = []
    if rules is None:
        rules = load_rules()[0]
    for old, _new in rules:
        m = re.search(re.escape(old), s)
        if m:
            line = s.count("\n", 0, m.start()) + 1
            hits.append((where, line, "规则未替换", old[:60]))
    for label, pat in SENSITIVE:
        for m in re.finditer(pat, s):
            frag = m.group(0)
            if label == "邮箱" and any(d in frag for d in EMAIL_ALLOW):
                continue
            line = s.count("\n", 0, m.start()) + 1
            hits.append((where, line, label, frag[:60]))
    return hits


def do_text(src, dst):
    rules, _ = load_rules()
    with open(src, encoding="utf-8") as f:
        s = f.read()
    out = _apply(s, rules)
    os.makedirs(os.path.dirname(os.path.abspath(dst)) or ".", exist_ok=True)
    with open(dst, "w", encoding="utf-8", newline="\n") as f:
        f.write(out)
    changed = sum(1 for o, _ in rules if o in s)
    print("ok %s -> %s (%d 条规则命中, %d bytes)" % (src, dst, changed, len(out.encode("utf-8"))))


def _fix_paragraph(para, rules):
    runs = para.runs
    if not runs:
        return False
    full = "".join(r.text for r in runs)
    target = _apply(full, rules)
    if target == full:
        return False
    if len(runs) == 1:
        runs[0].text = target
        return True
    for r in runs:
        r.text = _apply(r.text, rules)
    if "".join(r.text for r in runs) != target:
        # 词被拆在多个 run 里：整段重写，保留首 run 格式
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

    _t, rules = load_rules()
    prs = Presentation(src)
    changed = 0
    for slide in prs.slides:
        for shape in slide.shapes:
            for p in _iter_paragraphs(shape):
                if _fix_paragraph(p, rules):
                    changed += 1
        if slide.has_notes_slide:
            for p in slide.notes_slide.notes_text_frame.paragraphs:
                if _fix_paragraph(p, rules):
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

    if not os.path.exists(MAP_FILE):
        print("提示：没有 tools/desense.map.txt，只做结构性检查（IP/邮箱/手机/密钥）。")
        print("      要查公司名/人名残留，把 desense.map.example.txt 复制成 desense.map.txt 再填。\n")

    text_rules, ppt_rules = load_rules()
    total = 0
    for p in a.paths:
        if p.lower().endswith(".pptx"):
            body = pptx_text(p)
            # PPT 用独立规则：署名（公司名/人名）在 PPT 里是故意保留的，
            # 只查域名、路径、排期等技术项，否则会一直误报。
            hits = scan_text(body, p, rules=ppt_rules)
        else:
            with open(p, encoding="utf-8", errors="replace") as f:
                body = f.read()
            hits = scan_text(body, p, rules=text_rules)
        total += len(hits)
        if hits:
            print("\n## %s (%d)" % (p, len(hits)))
            seen = set()
            for _where, line, label, frag in hits[:40]:
                if (label, frag) in seen:
                    continue
                seen.add((label, frag))
                print("  L%-6d %-12s %s" % (line, label, frag))
    print("\n合计命中 %d 处" % total)
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
