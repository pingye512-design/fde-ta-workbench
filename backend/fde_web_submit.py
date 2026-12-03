#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
fde_web_submit.py - FDE 网页提交通道

供 Mac / iPad / 无桌面客户端的学员通过浏览器提交交付物。
服务端自动完成：
  - 文件名脱敏（手机号 / 身份证）
  - 文本文件内容脱敏（手机号 / 身份证 / 银行卡 / 邮箱 / 金额）
  - 按 GroupXX_公司_组长_类型_序号 重命名
  - 打包成 zip 并生成提交码

挂载到 app.py 的 Handler.do_GET / do_POST 中。
安全：本模块只处理腾讯课程交付文件，不上传任何文件列表到外部，
      不返回学员个人信息，提交码为唯一查询凭证。
"""

import cgi
import hashlib
import io
import json
import os
import random
import re
import shutil
import string
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.parse as up
import zipfile
from datetime import datetime, timezone, timedelta
from pathlib import Path

try:
    import segno  # 二维码生成（纯 Python，无额外依赖）
except Exception:
    segno = None

# 账号中心认证（用于助教下载等管理接口）
try:
    import org_auth_routes as _ORG
except Exception:
    _ORG = None

# 分组与建组（同场同组唯一、抢组提醒）
try:
    import fde_groups as _GRP
except Exception:
    _GRP = None

# 文件收集站（按场次/组归档 + 打包下载）
try:
    import fde_collect as _COL
except Exception:
    _COL = None

# 微信扫码免登录建组
try:
    import fde_scan as _SCAN
except Exception:
    _SCAN = None

# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------

MODULE_DIR = Path(__file__).resolve().parent
# 默认上传目录：若模块在 org_account/ 下（生产挂载位置），则退到同级 fde_web_submit/uploads
_default_upload = str(MODULE_DIR / "uploads")
if MODULE_DIR.name == "org_account":
    _default_upload = str(MODULE_DIR.parent / "fde_web_submit" / "uploads")
UPLOAD_DIR = Path(os.environ.get("FDE_UPLOAD_DIR", _default_upload))
MAX_UPLOAD_BYTES = int(os.environ.get("FDE_MAX_UPLOAD_BYTES", "300")) * 1024 * 1024  # 300 MB
ALLOWED_EXTS = {
    ".zip", ".json", ".pptx", ".pdf", ".docx", ".xlsx",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".mp4", ".mov", ".avi",
    ".csv", ".md", ".txt", ".html", ".xml", ".yaml", ".yml", ".log",
}

TEXT_EXTS = {".txt", ".md", ".csv", ".json", ".html", ".xml", ".yaml", ".yml", ".log"}

SLOT_NAMES = {
    "workbuddy": "WorkBuddy工程包",
    "ppt": "路演PPT",
    "demo": "Demo_Assets",
    "review": "线索与复盘",
}

CLASSROOM_DIR = UPLOAD_DIR / "_classroom"
CLASSROOM_STATE = CLASSROOM_DIR / "state.json"
CLASSROOM_LOCK = threading.RLock()
DEFAULT_PASSWORD = "CHANGE_ME_BEFORE_USE"
MANAGER_ROLES = {"sys_admin", "official_teacher", "fde_instructor", "fde_assistant"}
OFFICIAL_ROLE = "官方"
SITE_ROLE = "场地"
ROLE_ALIASES = {
    "官方老师": OFFICIAL_ROLE, "官方人员": OFFICIAL_ROLE, "腾讯云官方": OFFICIAL_ROLE,
    "场地老师": SITE_ROLE, "场地工作人员": SITE_ROLE,
}
COLLAB_ROLES = [
    "双向领航员",
    "现场观察家/起步探索者",
    "汇报人员",
    "信息记录员",
]
ARCHIVE_PROMPT = """请调用 workbuddy-case-archive 技能，把当前任务截至本条消息之前的对话和产物归档，最终只交付一个本地 ZIP 文件。

在 ZIP 内按最终交付物、对话、输入附件、过程材料和待确认文件分类。保留 Excel、PPT 等原件，HTML 带上可用的本地资源，任务生成的 Skill 保留完整目录。把最终成品和文件入口列在 ZIP 根目录的 CASE.md 里，缺项也在包内注明。

请直接执行并校验 ZIP，完成后返回这个 ZIP 文件。"""
REFERENCE_LINKS = [
    {"title": "FDE精英班-现场工作", "url": "https://www.workbuddy.cn/space/d/8UcFwMgjeLHbl6m3aIP9ot?shareId=a828bef2-53c7-4e4c-ae12-45ded134d699&ext2=copy_link"},
    {"title": "腾讯 WorkBuddy FDE精英班共创助教计划", "url": "https://workbuddy.link/p/Z6cDxulDNafTRPsvFkz3JW?source=2"},
    {"title": "FDE精英班助教专家报名表", "url": "https://saas.docs.qq.com/sheet/DVnJhU0xud0FMdEVncnhBSEtY?tab=000019"},
]

# ---------------------------------------------------------------------------
# 脱敏规则（与 fde_submit.py 保持一致）
# ---------------------------------------------------------------------------

SENSITIVE_RULES = [
    ("手机号", re.compile(r"(?<!\d)(1[3-9]\d)(\d{4})(\d{4})(?!\d)"),
     lambda m: f"{m.group(1)}****{m.group(3)}"),
    ("身份证", re.compile(r"(?<!\d)(\d{6})(\d{8})(\d{3}[\dXx])(?!\d)"),
     lambda m: f"{m.group(1)}********{m.group(3)[-1]}"),
    ("银行卡", re.compile(r"(?<!\d)(\d{4})\d{8,11}(\d{4})(?!\d)"),
     lambda m: f"{m.group(1)}****{m.group(2)}"),
    ("邮箱", re.compile(r"\b([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*(@[A-Za-z0-9.-]+\.[A-Za-z]{2,})"),
     lambda m: f"{m.group(1)}***{m.group(2)}"),
    ("金额", re.compile(r"(?<![0-9.])([¥￥$]?\s?)([1-9]\d{4,})(?:\.(\d{1,2}))?(?=\s*(?:元|块|万|RMB|USD|美元|人民币|,|，|。|\n))"),
     lambda m: f"{m.group(1)}**{m.group(2)[:1]}***"),
]


def desensitize_text(text: str) -> tuple[str, list]:
    hits = []
    for name, pattern, repl in SENSITIVE_RULES:
        def _sub(m, _n=name, _r=repl):
            try:
                out = _r(m)
            except Exception:
                out = "***"
            hits.append((_n, m.group(0), out))
            return out
        text = pattern.sub(_sub, text)
    return text, hits


def desensitize_filename(name: str) -> tuple[str, list]:
    hits = []
    for rule_name, pattern, repl in SENSITIVE_RULES[:2]:
        def _sub(m, _n=rule_name, _r=repl):
            try:
                out = _r(m)
            except Exception:
                out = "***"
            hits.append((f"文件名-{_n}", m.group(0), out))
            return out
        name = pattern.sub(_sub, name)
    return name, hits


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------

def _client_ip(handler) -> str:
    """取真实客户端 IP：nginx 会写 X-Real-IP，XFF 只信最后一段，绝不采信前端自填。"""
    try:
        real = str(handler.headers.get("X-Real-IP") or "").strip()
        if real:
            return real[:64]
        xff = str(handler.headers.get("X-Forwarded-For") or "").strip()
        if xff:
            last = [x.strip() for x in xff.split(",") if x.strip()]
            if last:
                return last[-1][:64]
        return str(getattr(handler, "client_address", ("", 0))[0] or "")[:64]
    except Exception:
        return ""


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _make_code() -> str:
    alphabet = string.ascii_uppercase + string.digits
    return "FDE-WEB-" + "".join(random.choices(alphabet, k=8))


def _safe_name(s: str) -> str:
    """去掉不宜出现在文件名里的字符。"""
    s = s.strip().replace(" ", "_")
    return re.sub(r'[\\/:*?"<>|]', "_", s)[:32]


def _json(handler, data, status=200):
    body = json.dumps(data, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)


def _error(handler, msg, status=400):
    _json(handler, {"ok": False, "msg": msg}, status)


def _send_file(handler, path: Path, filename: str):
    """发送本地文件作为下载响应。"""
    if not path.is_file():
        return _error(handler, "文件不存在", 404)
    try:
        data = path.read_bytes()
    except Exception:
        return _error(handler, "读取文件失败", 500)
    handler.send_response(200)
    handler.send_header("Content-Type", "application/zip")
    handler.send_header("Content-Length", str(len(data)))
    handler.send_header("Content-Disposition", f'attachment; filename="{filename}"')
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    try:
        handler.wfile.write(data)
    except (BrokenPipeError, ConnectionResetError):
        pass


def _send_any_file(handler, path: Path, filename: str, inline: bool = False):
    if not path.is_file():
        return _error(handler, "文件不存在", 404)
    import mimetypes
    data = path.read_bytes()
    mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    disposition = "inline" if inline and (mime.startswith("image/") or mime == "application/pdf") else "attachment"
    handler.send_response(200)
    handler.send_header("Content-Type", mime)
    handler.send_header("Content-Length", str(len(data)))
    quoted = up.quote(filename)
    handler.send_header("Content-Disposition", f"{disposition}; filename*=UTF-8''{quoted}")
    handler.send_header("Cache-Control", "private, no-store")
    handler.end_headers()
    try:
        handler.wfile.write(data)
    except (BrokenPipeError, ConnectionResetError):
        pass


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# FDE 课堂工作台：状态、权限、表格与图片解析
# ---------------------------------------------------------------------------

def _default_state():
    return {
        "version": 1,
        "settings": {
            "name": "FDE 精英班教室", "file_tab": "文件共享", "status": "准备中",
            "reward_contact": "v5884243a385",
            "reward_note": "个人榜前五名已获得 FDE 认证免费考试券，请联系群主官方企微兑现。",
            "group_count": "9",
            "client_download_url": "",
        },
        "assignments": {},
        "events": [],
        "rosters": {},
        "student_profiles": {},
        "outcomes": {},
        "travel": [],
        "imports": [],
        "resources": [],
        "ta_points": {"rules": [], "entries": []},
        "cert_mail": {},
        "fde_scores": {},
        "team_division": {},
        "faqs": [],
        "force_password_change": [],
        "audit": [],
        "groups": [],
        "group_pings": [],
    }


def _load_state():
    with CLASSROOM_LOCK:
        if not CLASSROOM_STATE.exists():
            return _default_state()
        try:
            state = json.loads(CLASSROOM_STATE.read_text(encoding="utf-8"))
        except Exception:
            state = _default_state()
        base = _default_state()
        for key, value in base.items():
            state.setdefault(key, value)
        return state


def _save_state(state):
    with CLASSROOM_LOCK:
        CLASSROOM_DIR.mkdir(parents=True, exist_ok=True)
        # 每次写入前留一份滚动快照，避免字段被旧版本写丢后无从恢复
        if CLASSROOM_STATE.exists():
            try:
                stamp = time.strftime("%Y%m%d-%H%M%S")
                shutil.copy2(str(CLASSROOM_STATE),
                             str(CLASSROOM_DIR / ("state.json.auto-" + stamp)))
                autos = sorted(CLASSROOM_DIR.glob("state.json.auto-*"))
                for stale in autos[:-40]:
                    try:
                        stale.unlink()
                    except Exception:
                        pass
            except Exception:
                pass
        temp = CLASSROOM_STATE.with_suffix(".tmp")
        temp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, CLASSROOM_STATE)


def _role_codes(user):
    return {r.get("code") for r in (user or {}).get("roles", [])}


def _role_of(assignment):
    role = str((assignment or {}).get("classroom_role", "")).strip()
    return ROLE_ALIASES.get(role, role)


def _is_manager(user, state=None):
    if not user:
        return False
    state = state or _load_state()
    if str(user.get("username", "")).lower() == "owner":
        return True
    role = _role_of(state.get("assignments", {}).get(user.get("username"), {}))
    return role in ("管理员", OFFICIAL_ROLE)


def _has_classroom_access(user, state=None):
    """课堂租户白名单：只有已分配课堂身份的账号可进入。"""
    if not user:
        return False
    state = state or _load_state()
    username = str(user.get("username", ""))
    return username.lower() == "owner" or username in state.get("assignments", {})


def _require_manager(handler):
    user = _require_org_user(handler)
    if not user:
        return None
    if not _is_manager(user):
        _error(handler, "需要助教或课堂管理员权限", 403)
        return None
    return user


def _audit(state, user, action, target="", before=None, after=None, reason=""):
    state["audit"].append({
        "id": "AUD-" + hashlib.sha1(f"{time.time_ns()}-{action}".encode()).hexdigest()[:10].upper(),
        "at": _now(), "operator": user.get("username", "system"),
        "operator_name": user.get("display_name") or user.get("username", "system"),
        "action": action, "target": target, "reason": reason,
        "before": before, "after": after,
    })
    state["audit"] = state["audit"][-2000:]


def _sync_student_profile(state, row, event_id=""):
    """Keep one durable profile per learner while attendance stays event-specific."""
    name = str((row or {}).get("name", "")).strip()
    if not name:
        return None
    fields = row.get("all_fields") if isinstance(row.get("all_fields"), dict) else {}
    username = str(row.get("username", "")).strip()
    profile_id = username or "NAME-" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:12].upper()
    profiles = state.setdefault("student_profiles", {})
    profile = profiles.get(profile_id) or {"id": profile_id, "name": name, "event_ids": [], "created_at": _now()}
    profile["name"] = name
    for key in ("username", "phone", "email", "company"):
        value = str(row.get(key, "")).strip()
        if value:
            profile[key] = value
    profile["industry"] = str(fields.get("行业", profile.get("industry", ""))).strip()
    profile["job_title"] = str(fields.get("职位", profile.get("job_title", ""))).strip()
    profile["workbuddy_type"] = str(fields.get("WorkBuddy使用类型", profile.get("workbuddy_type", ""))).strip()
    profile["tencent_ecosystem"] = bool(fields.get("腾讯生态用户", profile.get("tencent_ecosystem", False)))
    profile["notes"] = str(fields.get("长期档案备注", profile.get("notes", ""))).strip()
    profile["guest_type"] = str(row.get("guest_type", profile.get("guest_type", ""))).strip()
    if event_id and event_id not in profile["event_ids"]:
        profile["event_ids"].append(event_id)
    profile["updated_at"] = _now()
    profiles[profile_id] = profile
    return profile


def _read_json_body(handler, max_bytes=2_000_000):
    try:
        length = int(handler.headers.get("Content-Length", "0"))
    except Exception:
        length = 0
    if length <= 0 or length > max_bytes:
        return {}
    try:
        return json.loads(handler.rfile.read(length).decode("utf-8"))
    except Exception:
        return {}


def _parse_multipart(handler, max_bytes=MAX_UPLOAD_BYTES):
    content_type = handler.headers.get("Content-Type", "")
    if not content_type.startswith("multipart/form-data"):
        return {}, {}, "请使用 multipart/form-data 上传"
    try:
        total = int(handler.headers.get("Content-Length", "0"))
    except Exception:
        total = 0
    if total <= 0 or total > max_bytes:
        return {}, {}, "上传内容为空或超过大小限制"
    form = cgi.FieldStorage(
        fp=handler.rfile, headers=handler.headers,
        environ={"REQUEST_METHOD": "POST", "CONTENT_TYPE": content_type, "CONTENT_LENGTH": str(total)},
        keep_blank_values=True,
    )
    fields, files = {}, {}
    for key in form.keys():
        item = form[key]
        if isinstance(item, list):
            files[key] = [x for x in item if x.file and x.filename]
        elif item.file and item.filename:
            files[key] = [item]
        else:
            fields[key] = item.value if item.value else ""
    return fields, files, None


def _xlsx_rows(raw_bytes):
    """只用标准库读取 xlsx，返回所有工作表的非空行。"""
    def local(tag):
        return tag.rsplit("}", 1)[-1]
    import xml.etree.ElementTree as ET
    out, shared = [], []
    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root:
                shared.append("".join((n.text or "") for n in si.iter() if local(n.tag) == "t"))
        sheets = sorted(n for n in zf.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n))
        for sheet_name in sheets:
            root = ET.fromstring(zf.read(sheet_name))
            for row in (n for n in root.iter() if local(n.tag) == "row"):
                values = {}
                for cell in (n for n in row if local(n.tag) == "c"):
                    ref = cell.attrib.get("r", "A1")
                    col_letters = re.match(r"[A-Z]+", ref).group(0)
                    col = 0
                    for ch in col_letters:
                        col = col * 26 + ord(ch) - 64
                    typ = cell.attrib.get("t", "")
                    value = ""
                    if typ == "inlineStr":
                        value = "".join((n.text or "") for n in cell.iter() if local(n.tag) == "t")
                    else:
                        vnode = next((n for n in cell if local(n.tag) == "v"), None)
                        value = vnode.text if vnode is not None and vnode.text else ""
                        if typ == "s" and value.isdigit() and int(value) < len(shared):
                            value = shared[int(value)]
                    values[col] = str(value).strip()
                if values:
                    out.append([values.get(i, "") for i in range(1, max(values) + 1)])
    return out


HEADER_ALIASES = {
    "name": ["学员姓名", "学员", "姓名", "参训人", "人员姓名"],
    "assistant": ["助教", "带班助教", "助教老师", "专家助教"],
    "teacher": ["讲师", "老师", "授课老师", "FDE专家", "专家"],
    "date": ["受训日期", "培训日期", "日期", "上课日期", "场次日期"],
    "time": ["时间", "培训时间", "上课时间", "场次时间"],
    "address": ["地址", "地点", "培训地点", "上课地址", "详细地址"],
    "topic": ["课程内容", "讲课内容", "主题", "课程", "议程"],
    "group": ["组别", "组号", "小组", "分组"],
    "phone": ["手机", "手机号", "联系电话", "电话"],
    "company": ["公司", "企业", "单位", "公司名称"],
    "email": ["邮箱", "电子邮箱", "Email"],
}


def _normalize_header(value):
    return re.sub(r"[\s（()）:_：/\\-]", "", str(value or "")).lower()


def _table_records(rows):
    if not rows:
        return [], {}, True
    alias_norm = {k: {_normalize_header(x) for x in vals} for k, vals in HEADER_ALIASES.items()}
    best_i, best_map, best_score = 0, {}, -1
    for i, row in enumerate(rows[:30]):
        mapping = {}
        for idx, cell in enumerate(row):
            norm = _normalize_header(cell)
            for key, aliases in alias_norm.items():
                if norm in aliases or any(a and a in norm for a in aliases):
                    mapping.setdefault(key, idx)
        if len(mapping) > best_score:
            best_i, best_map, best_score = i, mapping, len(mapping)
    headers = rows[best_i]
    records = []
    for row in rows[best_i + 1:]:
        if not any(str(x).strip() for x in row):
            continue
        full = {str(headers[i]).strip() or f"列{i+1}": (row[i] if i < len(row) else "") for i in range(len(headers))}
        rec = {key: (row[idx] if idx < len(row) else "") for key, idx in best_map.items()}
        rec["all_fields"] = full
        records.append(rec)
    ambiguous = "name" not in best_map or best_score < 2
    return records, best_map, ambiguous


_GBK_INITIALS = [
    (-20319, "A"), (-20284, "B"), (-19776, "C"), (-19219, "D"), (-18711, "E"),
    (-18527, "F"), (-18240, "G"), (-17923, "H"), (-17418, "J"), (-16475, "K"),
    (-16213, "L"), (-15641, "M"), (-15166, "N"), (-14923, "O"), (-14915, "P"),
    (-14631, "Q"), (-14150, "R"), (-14091, "S"), (-13319, "T"), (-12839, "W"),
    (-12557, "X"), (-11848, "Y"), (-11056, "Z"),
]


def _chinese_initials(name):
    result = []
    for ch in re.sub(r"\s+", "", str(name or "")):
        if ch.isascii() and ch.isalnum():
            result.append(ch.upper())
            continue
        try:
            b = ch.encode("gbk")
        except Exception:
            continue
        if len(b) != 2:
            continue
        code = b[0] * 256 + b[1] - 65536
        letter = next((letter for threshold, letter in reversed(_GBK_INITIALS) if code >= threshold), "")
        if letter:
            result.append(letter)
    return "".join(result) or "STU"


def _date_digits(value):
    text = str(value or "")
    nums = re.findall(r"\d+", text)
    if len(nums) >= 3 and len(nums[0]) == 4:
        return f"{int(nums[0]) % 100:02d}{int(nums[1]):02d}{int(nums[2]):02d}"
    eight = re.search(r"(20\d{2})(\d{2})(\d{2})", text)
    if eight:
        return eight.group(1)[2:] + eight.group(2) + eight.group(3)
    return datetime.now().strftime("%y%m%d")


def _parse_ocr_text(text):
    clean = re.sub(r"[ \t]+", " ", text or "")
    date_match = re.search(r"(20\d{2})\s*[年./-]\s*(\d{1,2})\s*[月./-]\s*(\d{1,2})", clean)
    if not date_match:
        date_match = re.search(r"(\d{1,2})\s*月\s*(\d{1,2})\s*日", clean)
    time_match = re.search(r"(\d{1,2}:\d{2})\s*[-—~至]\s*(\d{1,2}:\d{2})", clean)
    addr_match = re.search(r"(?:活动地址|培训地点|活动地点|上课地址|地址)\s*[：:]?\s*([^\n]{4,60})", clean)
    teachers = []
    for m in re.finditer(r"([^\n|｜]{2,8})\s*[|｜]\s*(?:腾讯\s*)?FDE\s*专家", clean, re.I):
        name = re.sub(r".*[：:]", "", m.group(1)).strip()
        if name and name not in teachers:
            teachers.append(name)
    return {
        "date": (f"{date_match.group(1)}-{int(date_match.group(2)):02d}-{int(date_match.group(3)):02d}" if date_match and len(date_match.groups()) == 3 else ""),
        "time": (f"{time_match.group(1)}-{time_match.group(2)}" if time_match else ""),
        "address": (addr_match.group(1).strip(" ，。") if addr_match else ""),
        "teachers": teachers,
        "raw_text": text,
    }


def _parse_travel_ocr(text):
    clean = re.sub(r"[ \t]+", " ", text or "")
    date = ""
    dm = re.search(r"(20\d{2})\s*[年./-]\s*(\d{1,2})\s*[月./-]\s*(\d{1,2})", clean)
    if dm:
        date = f"{dm.group(1)}-{int(dm.group(2)):02d}-{int(dm.group(3)):02d}"
    elif re.search(r"(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]", clean):
        m = re.search(r"(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]", clean)
        date = f"{datetime.now().year}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
    times = re.findall(r"(?<!\d)([0-2]?\d:[0-5]\d)(?!\d)", clean)
    flight = re.search(r"\b([A-Z]{2}\s?\d{3,4})\b", clean, re.I)
    train = re.search(r"\b([GDCZTK]\s?\d{1,4})\b", clean, re.I)
    gate = re.search(r"(?:登机口|登机门|Gate)\s*[：:]?\s*([A-Z]?\d{1,3}[A-Z]?)", clean, re.I)
    platform = re.search(r"(?:检票口|站台|候车区)\s*[：:]?\s*([^\s，。,;；]{1,12})", clean)
    prices = []
    for m in re.finditer(r"(?:[¥￥]\s*|(?:票价|金额|合计|房费|价格)\s*[：:]?\s*)(\d+(?:\.\d{1,2})?)", clean):
        try:
            value = float(m.group(1))
            if value > 0 and value not in prices:
                prices.append(value)
        except Exception:
            pass
    hotel = ""
    hm = re.search(r"([^\n]{2,30}(?:酒店|宾馆|公寓|Hotel))", clean, re.I)
    if hm:
        hotel = hm.group(1).strip(" ：:")
    type_name = "hotel" if hotel else ("flight" if flight else ("train" if train else "other"))
    stations = []
    for m in re.finditer(r"([\u4e00-\u9fff]{2,12}(?:站|机场|航站楼))", clean):
        val = m.group(1)
        if val not in stations:
            stations.append(val)
    duration = ""
    dur = re.search(r"(?:用时|历时|时长|耗时)\s*[：:]?\s*([^\n，。]{2,18})", clean)
    if dur:
        duration = dur.group(1).strip()
    depart_at = f"{date}T{times[0]}:00+08:00" if date and times else ""
    title = hotel or ((flight.group(1).replace(" ", "").upper()) if flight else ((train.group(1).replace(" ", "").upper()) if train else "待确认行程"))
    return {
        "type": type_name, "title": title, "date": date,
        "departure_time": times[0] if times else "", "arrival_time": times[1] if len(times) > 1 else "",
        "depart_at": depart_at, "flight_no": flight.group(1).replace(" ", "").upper() if flight else "",
        "train_no": train.group(1).replace(" ", "").upper() if train else "",
        "gate": gate.group(1) if gate else "", "platform": platform.group(1) if platform else "",
        "from": stations[0] if stations else "", "to": stations[1] if len(stations) > 1 else (hotel or ""),
        "hotel": hotel, "duration": duration, "prices": prices,
        "price": prices[-1] if prices else None, "currency": "CNY", "raw_text": text,
    }


def _travel_reminders(item):
    if not item.get("depart_at"):
        return []
    try:
        departure = datetime.fromisoformat(item["depart_at"])
    except Exception:
        return []
    if item.get("type") == "flight":
        offsets = [(24 * 60, "确认航班与在线值机"), (180, "准备出发去机场"), (90, "通过安检并前往登机口"), (40, "到达登机口等候登机")]
    elif item.get("type") == "train":
        offsets = [(12 * 60, "确认车次、车站与证件"), (120, "准备出发去火车站"), (45, "进入候车区并确认检票口"), (20, "准备检票上车")]
    elif item.get("type") == "hotel":
        offsets = [(24 * 60, "确认酒店预订与入住凭证"), (120, "规划前往酒店路线")]
    else:
        offsets = [(24 * 60, "确认行程信息"), (120, "准备出发")]
    return [{"at": (departure - timedelta(minutes=mins)).isoformat(), "text": text, "done": False} for mins, text in offsets]


def _ocr_image(raw_bytes, suffix=".png"):
    CLASSROOM_DIR.mkdir(parents=True, exist_ok=True)
    temp = CLASSROOM_DIR / f"ocr-{time.time_ns()}{suffix}"
    try:
        # 手机截图/海报先放大去噪，中文识别率更高
        from PIL import Image, ImageOps
        buf = io.BytesIO(raw_bytes)
        img = Image.open(buf)
        img = img.convert("L")
        img = ImageOps.autocontrast(img)
        if img.width < 1600:
            scale = max(2, int(1600 / max(img.width, 1)) + 1)
            img = img.resize((img.width * scale, img.height * scale), Image.LANCZOS)
        out = io.BytesIO()
        img.save(out, format="PNG")
        raw_bytes = out.getvalue()
        temp = temp.with_suffix(".png")
    except Exception:
        pass
    temp.write_bytes(raw_bytes)
    try:
        proc = subprocess.run(
            ["tesseract", str(temp), "stdout", "-l", "chi_sim+eng", "--psm", "6"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=90, check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.decode("utf-8", "ignore")[-300:])
        return proc.stdout.decode("utf-8", "ignore")
    finally:
        try:
            temp.unlink()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# 上传处理
# ---------------------------------------------------------------------------

def _process_upload(handler, fields, files, code: str, user=None):
    group = fields.get("group", "").strip()
    company = fields.get("company", "").strip()
    leader = fields.get("leader", "").strip()

    if not re.fullmatch(r"\d{1,2}", group):
        return None, "组号必须是 1-2 位数字"
    if not company:
        return None, "请填写公司简称"
    if not leader:
        return None, "请填写组长姓名"

    group_num = int(group)
    group_label = f"Group{group_num:02d}"
    safe_company = _safe_name(company)
    safe_leader = _safe_name(leader)

    base_name = f"{group_label}_{safe_company}_{safe_leader}_网页提交"
    work_dir = UPLOAD_DIR / code
    work_dir.mkdir(parents=True, exist_ok=True)

    manifest = {
        "code": code,
        "group": group_label,
        "company": company,
        "leader": leader,
        "submitted_at": _now(),
        "owner_username": (user or {}).get("username", ""),
        "owner_name": (user or {}).get("display_name", ""),
        "ip": handler.client_address[0],
        "files": [],
        "desensitization": [],
    }

    # 每个类别建子目录
    for slot in SLOT_NAMES:
        (work_dir / SLOT_NAMES[slot]).mkdir(exist_ok=True)

    total_hits = []
    seen_slots = set()

    for slot, fobjs in files.items():
        if slot not in SLOT_NAMES:
            continue
        seen_slots.add(slot)
        slot_dir = work_dir / SLOT_NAMES[slot]
        for idx, fobj in enumerate(fobjs, start=1):
            raw_name = fobj.filename or "unnamed"
            ext = Path(raw_name).suffix.lower()
            if ext not in ALLOWED_EXTS:
                return None, f"不支持的文件类型：{raw_name}"

            # 文件名脱敏
            clean_name, name_hits = desensitize_filename(raw_name)
            total_hits.extend(name_hits)

            # 标准命名
            slot_label = {
                "workbuddy": "工程包",
                "ppt": "路演",
                "demo": "素材",
                "review": "复盘",
            }[slot]
            std_name = f"{group_label}_{safe_company}_{safe_leader}_{slot_label}_{idx:02d}{ext}"

            # 读取并保存（先写原始字节，文本文件再做内容脱敏）
            raw_bytes = fobj.file.read()
            target_path = slot_dir / std_name
            target_path.write_bytes(raw_bytes)

            content_hits = []
            if ext in TEXT_EXTS:
                try:
                    text = raw_bytes.decode("utf-8")
                    new_text, content_hits = desensitize_text(text)
                    target_path.write_text(new_text, encoding="utf-8")
                except UnicodeDecodeError:
                    pass

            total_hits.extend(content_hits)
            manifest["files"].append({
                "slot": slot,
                "original_name": raw_name,
                "saved_as": std_name,
                "sha256": _file_sha256(target_path),
                "size": target_path.stat().st_size,
                "desensitized": bool(name_hits or content_hits),
            })

    if not manifest["files"]:
        shutil.rmtree(work_dir, ignore_errors=True)
        return None, "请至少上传一个文件"

    # 生成脱敏报告
    report_lines = [
        f"# {base_name} 脱敏报告",
        "",
        f"- 提交码：{code}",
        f"- 提交时间：{manifest['submitted_at']}",
        f"- 组号：{group_label}",
        f"- 公司：{company}",
        f"- 组长：{leader}",
        "",
        "## 脱敏命中记录",
        "",
    ]
    if total_hits:
        for rule, original, replaced in total_hits:
            report_lines.append(f"- **{rule}**：`{original}` → `{replaced}`")
    else:
        report_lines.append("- 未命中敏感信息")
    report_lines.append("")
    report_lines.append("## 文件清单")
    report_lines.append("")
    for f in manifest["files"]:
        report_lines.append(f"- `{f['saved_as']}`（原文件名：{f['original_name']}）")
    report_path = work_dir / "脱敏报告.md"
    report_path.write_text("\n".join(report_lines), encoding="utf-8")

    # 打包
    zip_path = work_dir / f"{base_name}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for item in work_dir.iterdir():
            if item.name == f"{base_name}.zip":
                continue
            if item.is_dir():
                for sub in item.rglob("*"):
                    if sub.is_file():
                        zf.write(sub, arcname=f"{base_name}/{item.name}/{sub.name}")
            elif item.is_file():
                zf.write(item, arcname=f"{base_name}/{item.name}")

    manifest["zip"] = str(zip_path.relative_to(UPLOAD_DIR))
    manifest["desensitization"] = [
        {"rule": r, "original": o, "replaced": rp} for r, o, rp in total_hits
    ]

    # 写 manifest
    (work_dir / "MANIFEST.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    return manifest, None


# ---------------------------------------------------------------------------
# 路由处理
# ---------------------------------------------------------------------------

def handle_post_upload(handler, path):
    user = _require_org_user(handler)
    if not user:
        return
    if user.get("username") in _load_state().get("force_password_change", []):
        return _error(handler, "首次登录请先修改默认密码", 403)

    code = _make_code()
    # 确保 code 不重复
    while (UPLOAD_DIR / code).exists():
        code = _make_code()

    fields, files, err = _parse_multipart(handler)
    if err:
        return _error(handler, err)

    manifest, err = _process_upload(handler, fields, files, code, user)
    if err:
        return _error(handler, err)

    _json(handler, {
        "ok": True,
        "code": code,
        "msg": "提交成功，请保存提交码",
        "file_count": len(manifest["files"]),
        "desensitized_count": sum(1 for f in manifest["files"] if f["desensitized"]),
    })


def handle_get_status(handler, path):
    user = _require_org_user(handler)
    if not user:
        return
    query = up.urlparse(path).query
    params = up.parse_qs(query)
    code = (params.get("code") or [""])[0].strip()
    if not re.fullmatch(r"FDE-WEB-[A-Z0-9]{8}", code):
        return _error(handler, "提交码格式不正确")

    manifest_path = UPLOAD_DIR / code / "MANIFEST.json"
    if not manifest_path.exists():
        return _error(handler, "提交码不存在", 404)

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception:
        return _error(handler, "读取提交记录失败", 500)

    if not _can_access_manifest(user, manifest):
        return _error(handler, "无权查看该提交", 403)
    _json(handler, {
        "ok": True,
        "code": manifest.get("code"),
        "group": manifest.get("group"),
        "submitted_at": manifest.get("submitted_at"),
        "file_count": len(manifest.get("files", [])),
        "files": [
            {"slot": f["slot"], "saved_as": f["saved_as"], "size": f["size"]}
            for f in manifest.get("files", [])
        ],
    })


def _require_org_user(handler):
    """验证当前请求是否属于本组织已登录用户。"""
    if _ORG is None:
        _json(handler, {"ok": False, "msg": "认证模块未加载"}, 500)
        return None
    token = _ORG._token(handler)
    user = _ORG._org_user(token)
    if not user or user.get("guest"):
        _json(handler, {"ok": False, "msg": "未登录"}, 401)
        return None
    return user


def _can_access_manifest(user, manifest):
    if _is_manager(user):
        return True
    owner = manifest.get("owner_username")
    return bool(owner and owner == user.get("username"))


def handle_get_download(handler, path):
    """助教下载完整交付包（需登录本组织账号）。"""
    user = _require_org_user(handler)
    if not user:
        return

    query = up.urlparse(path).query
    params = up.parse_qs(query)
    code = (params.get("code") or [""])[0].strip()
    if not re.fullmatch(r"FDE-WEB-[A-Z0-9]{8}", code):
        return _error(handler, "提交码格式不正确")

    manifest_path = UPLOAD_DIR / code / "MANIFEST.json"
    if not manifest_path.exists():
        return _error(handler, "提交码不存在", 404)

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception:
        return _error(handler, "读取提交记录失败", 500)

    if not _can_access_manifest(user, manifest):
        return _error(handler, "无权下载该提交", 403)
    zip_name = manifest.get("zip", "")
    if not zip_name:
        return _error(handler, "打包记录缺失", 500)

    zip_path = UPLOAD_DIR / zip_name
    if not zip_path.is_file():
        return _error(handler, "交付包不存在", 404)

    safe_filename = f"{manifest.get('group', 'Group')}_{manifest.get('company', '公司')}_{manifest.get('leader', '组长')}_网页提交.zip"
    safe_filename = re.sub(r'[\\/:*?"<>|]', "_", safe_filename)
    _send_file(handler, zip_path, safe_filename)


_CITY_RE = re.compile(
    "北京|上海|天津|重庆|广州|深圳|杭州|南京|成都|武汉|西安|长沙|合肥|郑州|济南|青岛|苏州|宁波|厦门|福州|"
    "南昌|昆明|贵阳|南宁|海口|沈阳|大连|哈尔滨|长春|石家庄|太原|兰州|银川|西宁|乌鲁木齐|呼和浩特|拉萨|"
    "无锡|佛山|东莞|珠海|温州|常州|徐州|烟台|泉州|嘉兴|南通|扬州|绍兴|台州|金华|保定|洛阳|唐山|临沂|"
    "潍坊|盐城|泰州|镇江|湖州|中山|惠州|汕头|湛江|江门|肇庆|桂林|柳州|株洲|湘潭|衡阳|岳阳|常德|郴州|"
    "宜昌|襄阳|荆州|黄石|十堰|绵阳|德阳|宜宾|遵义|曲靖|大理|三亚|香港|澳门|台北"
)
_PLACE_DROP = " \u3000\t·•．.,，。;；:：()（）[]【】<>《》/\\|~*\"'-—_"
_PLACE_NOISE = ("腾讯", "workbuddy", "fde", "精英班", "敏捷班", "深度班", "站", "场次", "场")


def _norm_date(text):
    """把各种手写日期统一成 YYYY-MM-DD；认不出就原样返回。"""
    raw = str(text or "").strip()
    if not raw:
        return ""
    t = raw.replace("年", "-").replace("月", "-").replace("日", "").replace("/", "-").replace(".", "-")
    m = re.search(r"(\d{4})\D+(\d{1,2})\D+(\d{1,2})", t)
    if m:
        try:
            return "%04d-%02d-%02d" % (int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except Exception:
            return raw
    m = re.search(r"(?<!\d)(\d{1,2})\D+(\d{1,2})(?!\d)", t)
    if m:
        try:
            return "%04d-%02d-%02d" % (datetime.now().year, int(m.group(1)), int(m.group(2)))
        except Exception:
            return raw
    return raw


def _event_city(*texts):
    """从地址/标题里认出城市，用于生成标准表名。"""
    for text in texts:
        t = str(text or "").strip()
        if not t:
            continue
        m = _CITY_RE.search(t)
        if m:
            return m.group(0)
        m = re.search(r"([\u4e00-\u9fa5]{2,3})市", t)
        if m:
            return m.group(1)
    return ""


def _norm_place(text):
    """场地名归一：去空白标点、去通用词、忽略大小写。"""
    t = unicodedata.normalize("NFKC", str(text or "")).lower()
    if not t:
        return ""
    for ch in _PLACE_DROP:
        t = t.replace(ch, "")
    for word in _PLACE_NOISE:
        t = t.replace(word, "")
    return t.strip()


def _same_place(a, b):
    """同一个场地：完全相同、互相包含、或字符高度重合（书写顺序不同也算同一处）。"""
    if not a or not b:
        return False
    if a == b:
        return True
    if a in b or b in a:
        return True
    sa, sb = set(a), set(b)
    inter = len(sa & sb)
    if not inter:
        return False
    return inter / min(len(sa), len(sb)) >= 0.8


def _event_place_tokens(event):
    return [p for p in (_norm_place(event.get("address")), _norm_place(event.get("city")),
                        _norm_place(event.get("title"))) if p]


def _match_event(state, date_text, address_text="", city_text="", title_text=""):
    """日期一致、场地写的是同一处 → 视为同一场，返回已存在的场次。"""
    ndate = _norm_date(date_text)
    if not ndate:
        return None
    incoming = [p for p in (_norm_place(address_text), _norm_place(city_text),
                            _norm_place(title_text)) if p]
    same_day = [e for e in state.get("events", []) if _norm_date(e.get("date")) == ndate]
    if not same_day:
        return None
    if not incoming:
        return same_day[0] if len(same_day) == 1 else None
    for event in same_day:
        for mine in incoming:
            for theirs in _event_place_tokens(event):
                if _same_place(mine, theirs):
                    return event
    return None


def _standard_event_title(city):
    """场次表名的唯一格式，不接受手填。"""
    city = str(city or "").strip()
    if not city:
        return "腾讯 WorkBuddy FDE 精英班"
    return "腾讯 WorkBuddy FDE 精英班（%s站）" % city


_EVENT_FILL_KEYS = ("date", "time", "city", "address", "topic", "teachers", "assistants", "group_count")


def _extract_event_fields(text):
    """从海报/通知/群消息的文字里提炼场次字段，供新建或补录使用。"""
    raw = str(text or "")
    clean = re.sub(r"[ \t]+", " ", raw)
    fields = {"raw_text": raw[:4000]}

    dm = re.search(r"(20\d{2})\s*[年./-]\s*(\d{1,2})\s*[月./-]\s*(\d{1,2})", clean)
    if dm:
        fields["date"] = "%04d-%02d-%02d" % (int(dm.group(1)), int(dm.group(2)), int(dm.group(3)))
    else:
        dm = re.search(r"(?<!\d)(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]", clean)
        if dm:
            fields["date"] = "%04d-%02d-%02d" % (datetime.now().year, int(dm.group(1)), int(dm.group(2)))
        else:
            dm = re.search(r"(20\d{2})(\d{2})(\d{2})(?!\d)", clean)
            if dm:
                fields["date"] = "%s-%s-%s" % (dm.group(1), dm.group(2), dm.group(3))

    tm = re.search(r"(\d{1,2}[:：]\d{2})\s*[-—~～－至到]\s*(\d{1,2}[:：]\d{2})", clean)
    if tm:
        fields["time"] = "%s-%s" % (tm.group(1).replace("：", ":"), tm.group(2).replace("：", ":"))
    else:
        tm = re.search(r"(?<![\d:])(\d{1,2})\s*[:：]\s*(\d{2})(?![\d:])", clean)
        if tm:
            fields["time"] = "%02d:%s" % (int(tm.group(1)), tm.group(2))

    am = re.search(r"(?:活动地址|培训地址|培训地点|活动地点|上课地址|上课地点|会议地点|场地|地址|地点|会场)\s*[：:]?\s*([^\n，。；]{4,60})", clean)
    if am:
        fields["address"] = am.group(1).strip(" 　，。；、|")
    if not fields.get("address"):
        # OCR 把「地点」认花了时的兜底：找带场地特征的那一行
        for line in clean.split("\n"):
            t = line.strip(" 　|｜")
            if 6 <= len(t) <= 60 and re.search(r"(酒店|宾馆|饭店|大厦|中心|园区|学院|大学|会议|会堂|展厅|号楼|栋|层)", t) \
                    and not re.match(r"^(主题|讲师|助教|课程|议程|联系人)", t):
                fields["address"] = re.sub(r"^.*?[：:]", "", t).strip(" 　，。；、|") or t
                break

    km = re.search(r"(?:主题|课程|议题|内容|分享主题)\s*[：:]\s*([^\n]{2,40})", clean)
    if km:
        fields["topic"] = km.group(1).strip(" 　，。；|")

    names = []
    for m in re.finditer(r"(?:讲师|老师|专家)\s*[：:]\s*([^\n]{2,40})", clean):
        for part in re.split(r"[、,，/\s]+", m.group(1)):
            part = part.strip(" 　")
            if part and part not in names and len(part) <= 12:
                names.append(part)
    for m in re.finditer(r"([^\n|｜]{2,8})\s*[|｜]\s*(?:腾讯\s*)?FDE\s*专家", clean, re.I):
        name = re.sub(r".*[：:]", "", m.group(1)).strip()
        if name and name not in names:
            names.append(name)
    if names:
        fields["teachers"] = names

    am2 = re.search(r"助教\s*[：:]\s*([^\n]{2,40})", clean)
    if am2:
        fields["assistants"] = [p.strip() for p in re.split(r"[、,，/\s]+", am2.group(1)) if p.strip() and len(p.strip()) <= 12]

    gm = re.search(r"([一二三四五六七八九十\d]{1,3})\s*(?:个)?\s*组", clean)
    if gm:
        fields["group_count"] = gm.group(1)

    if _GRP is not None:
        _days = _GRP.detect_days(clean)
        if _days:
            fields["days"] = _days
            fields["class_type"] = "agile" if _days == 1 else "deep"

    city = _event_city(fields.get("address", ""), clean)
    if city:
        fields["city"] = city
    if city or fields.get("date"):
        fields["title"] = _standard_event_title(city)
    return fields


def _missing_event_fields(event):
    labels = {"date": "日期", "time": "时间", "city": "城市", "address": "场地地址",
              "topic": "主题", "teachers": "讲师", "assistants": "助教", "group_count": "分组数"}
    missing = []
    for key in _EVENT_FILL_KEYS:
        value = event.get(key)
        if isinstance(value, list):
            if not value:
                missing.append(labels.get(key, key))
        elif not str(value or "").strip():
            missing.append(labels.get(key, key))
    return missing


def _event_id(date_text="", place_text="", address=""):
    """场次主键只由「日期+场地」决定：时间或书写差异不会产生重复场次。"""
    seed = "%s|%s" % (_norm_date(date_text), _norm_place(place_text) or _norm_place(address))
    return "EVT-" + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:10].upper()


def _list_submissions(user):
    rows = []
    if not UPLOAD_DIR.exists():
        return rows
    for folder in UPLOAD_DIR.glob("FDE-WEB-*"):
        manifest_path = folder / "MANIFEST.json"
        if not manifest_path.is_file():
            continue
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if _can_access_manifest(user, manifest):
            rows.append({
                "code": manifest.get("code"), "group": manifest.get("group"),
                "company": manifest.get("company"), "leader": manifest.get("leader"),
                "owner_username": manifest.get("owner_username"),
                "owner_name": manifest.get("owner_name"),
                "submitted_at": manifest.get("submitted_at"),
                "file_count": len(manifest.get("files", [])),
            })
    return sorted(rows, key=lambda x: x.get("submitted_at") or "", reverse=True)


def _resource_visible(user, item, state):
    if _is_manager(user, state):
        return True
    visibility = item.get("visibility", "all")
    target = item.get("target", "")
    if visibility == "all":
        return True
    if visibility == "users":
        return user.get("username") in [x.strip() for x in target.split(",") if x.strip()]
    if visibility == "group":
        assignment = state.get("assignments", {}).get(user.get("username"), {})
        return assignment.get("group") == target
    if visibility == "event":
        assignment = state.get("assignments", {}).get(user.get("username"), {})
        return bool(target) and str(assignment.get("event_id", "")) == str(target)
    return False


def _student_events(state, assignment, username):
    """学员只看到与自己相关的场次字段，不再下发全场人数、评分、助教分工等。"""
    own_group = (assignment or {}).get("group", "")
    keep = ("id", "date", "time", "title", "topic", "address", "city")
    out = []
    for event in state.get("events", []):
        if event.get("restricted") and username not in event.get("student_usernames", []) and own_group not in event.get("groups", []):
            continue
        item = {k: event.get(k) for k in keep if event.get(k) is not None}
        chats = [g for g in event.get("group_chats", []) if not g.get("group") or g.get("group") == own_group]
        if chats:
            item["group_chats"] = chats
        out.append(item)
    return out


UPLOAD_TOKENS = ("students", "official", "site")
UPLOAD_TOKEN_LABELS = {"students": "本组学员", "official": "官方老师", "site": "场地老师"}


def _upload_tokens_from(value):
    """把设置值解析成上传权限集合：students / official / site 可任意组合。"""
    raw = str(value if value is not None else "1").strip()
    if raw in ("", "0", "false", "off", "none"):
        return set()
    if raw in ("1", "true", "on"):
        return {"students"}
    tokens = set()
    for part in raw.replace("，", ",").replace(";", ",").split(","):
        key = part.strip().lower()
        if not key:
            continue
        if key in UPLOAD_TOKENS:
            tokens.add(key)
        elif key in ("student", "students", "学员", "学员上传", "本组学员"):
            tokens.add("students")
        elif key in ("official", "official_teacher", "官方", "官方老师", "官方人员"):
            tokens.add("official")
        elif key in ("site", "site_teacher", "场地", "场地老师", "场地工作人员"):
            tokens.add("site")
    return tokens


def _upload_tokens(state):
    return _upload_tokens_from(state.get("settings", {}).get("group_upload_enabled", "1"))


def _group_upload_open(state):
    return "students" in _upload_tokens(state)


def handle_post_group_upload(handler, path):
    """学员向本组共享区上传文件（需助教开启「允许本组学员上传」）。"""
    user = _require_org_user(handler)
    if not user:
        return
    state = _load_state()
    if not _has_classroom_access(user, state):
        return _error(handler, "当前账号未获 FDE 课堂工作台授权", 403)
    manager = _is_manager(user, state)
    assignment = state.get("assignments", {}).get(user.get("username"), {})
    role = _role_of(assignment)
    own_group = (assignment.get("group") or "").strip()
    tokens = _upload_tokens(state)
    if not manager:
        if role == OFFICIAL_ROLE and "official" not in tokens:
            return _error(handler, "助教暂未开放官方老师上传", 403)
        if role == SITE_ROLE and "site" not in tokens:
            return _error(handler, "助教暂未开放场地老师上传", 403)
        if role not in (OFFICIAL_ROLE, SITE_ROLE):
            if not own_group:
                return _error(handler, "还没有给你分配组别，请联系助教", 403)
            if "students" not in tokens:
                return _error(handler, "助教暂未开放组内上传", 403)
    fields, files, err = _parse_multipart(handler)
    if err:
        return _error(handler, err)
    fobj = next(iter(files.get("file") or ()), None)
    if fobj is None:
        return _error(handler, "请选择要上传的文件")
    raw = fobj.file.read()
    if len(raw) > MAX_UPLOAD_BYTES:
        return _error(handler, "文件超过大小限制")
    rid = "RES-" + hashlib.sha1(f"{time.time_ns()}|{fobj.filename}".encode()).hexdigest()[:10].upper()
    ext = Path(fobj.filename or "file").suffix.lower()
    resource_dir = CLASSROOM_DIR / "resources"
    resource_dir.mkdir(parents=True, exist_ok=True)
    saved = resource_dir / f"{rid}{ext}"
    saved.write_bytes(raw)
    body_event = _score_text(fields.get("event_id"), 64) or str(assignment.get("event_id", "")).strip()
    if manager or role == OFFICIAL_ROLE:
        group = _score_text(fields.get("group") or own_group, 30)
        visibility, target = ("all", "") if manager else ("users", str(user.get("username", "")))
    elif role == SITE_ROLE:
        group, visibility, target = "", "event", body_event
    else:
        group, visibility, target = own_group, "group", own_group
    item = {
        "id": rid, "title": _score_text(fields.get("title") or fobj.filename, 80),
        "original_name": fobj.filename, "saved_as": saved.name,
        "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
        "visibility": visibility, "target": target,
        "event_id": body_event, "group": group,
        "category": "group_share",
        "issued_by": user.get("username"), "issued_by_name": user.get("display_name"), "issued_at": _now(),
        "uploaded_by": ("student" if role not in (OFFICIAL_ROLE, SITE_ROLE) else role) if not manager else "manager",
    }
    state["resources"].append(item)
    _audit(state, user, "上传到共享区", rid, None, item, _score_text(fields.get("reason"), 120))
    _save_state(state)
    _json(handler, {"ok": True, "resource": item})


CASE_REQUIRED_DIRS = {
    "最终交付物": ("最终交付物", "01_最终交付物", "deliverables", "final"),
    "对话": ("对话", "02_对话", "chat", "conversation"),
    "输入附件": ("输入附件", "03_输入附件", "inputs", "attachments"),
    "过程材料": ("过程材料", "04_过程材料", "process", "materials"),
    "待确认文件": ("待确认文件", "05_待确认文件", "pending", "todo"),
}
CASE_MAX_BYTES = 200 * 1024 * 1024


def _zip_case_report(raw):
    """校验上传 ZIP 的格式与结构。

    认可的两种结构：
      A 案例归档包：根目录 CASE.md + 五个分类目录（最终交付物/对话/输入附件/过程材料/待确认文件）
      B 技能包：SKILL.md + references/ 或 scripts/ 等子目录（如 workbuddy-case-archive.zip 示例包）
    """
    problems, notes = [], []
    base = {"ok": False, "profile": "", "problems": problems, "notes": notes,
            "files": 0, "dirs": [], "size": len(raw), "preview": []}
    if not raw:
        problems.append("上传内容为空")
        return base
    if len(raw) > CASE_MAX_BYTES:
        problems.append("文件超过 200MB，请精简后重试")
        return base
    if raw[:2] != b"PK":
        problems.append("不是 ZIP 压缩包（请用 .zip 格式提交，不要直接发文件夹或其他压缩格式）")
        return base
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
        bad = zf.testzip()
        names = [n for n in zf.namelist() if not n.endswith("/")]
    except Exception:
        problems.append("不是有效的 ZIP 文件（可能已损坏或未压缩完成）")
        return base
    if bad:
        problems.append("ZIP 内文件损坏：%s" % str(bad)[:60])
        return base
    if not names:
        problems.append("ZIP 里没有任何文件")
        return base
    base["files"] = len(names)
    base["preview"] = names[:20]
    for n in names:
        if n.startswith("/") or ".." in n.split("/") or ":" in n.split("/")[0]:
            problems.append("包含非法路径：%s" % n[:60])
            return base
    roots = {n.split("/")[0] for n in names}
    prefix = ""
    if len(roots) == 1 and all("/" in n for n in names):
        prefix = roots.pop() + "/"
        notes.append("已自动忽略统一外层目录：%s" % prefix.rstrip("/"))
    rel = [n[len(prefix):] if n.startswith(prefix) else n for n in names]
    dirs = sorted({r.split("/")[0] for r in rel if "/" in r})
    base["dirs"] = dirs[:12]

    # A 案例归档包
    problems_a = []
    if "CASE.md" not in rel:
        problems_a.append("根目录缺少 CASE.md（成品与文件入口清单）")
    for label, aliases in CASE_REQUIRED_DIRS.items():
        if not next((a for a in aliases if a in dirs), None):
            problems_a.append("缺少分类目录「%s」（命名可用：%s）" % (label, " / ".join(aliases)))
    if len(rel) < 4:
        problems_a.append("文件数量过少（当前 %d 个），归档应包含成品、对话记录、输入附件与过程材料" % len(rel))
    if not problems_a:
        base.update(ok=True, profile="案例归档包")
        return base

    # B 技能包
    problems_b = []
    skill_md = next((r for r in rel if r == "SKILL.md" or r.endswith("/SKILL.md")), None)
    if not skill_md:
        problems_b.append("没有找到 SKILL.md")
    if not any(d in ("references", "scripts", "assets", "templates") for d in dirs):
        problems_b.append("缺少 references/ 、scripts/ 等资源子目录")
    if len(rel) < 2:
        problems_b.append("文件数量过少（当前 %d 个）" % len(rel))
    if not problems_b:
        base.update(ok=True, profile="技能包", notes=notes + ["按技能包结构（SKILL.md + 资源目录）通过校验"])
        return base

    problems.extend(problems_a)
    problems.append("也不符合技能包结构：%s" % "；".join(problems_b))
    return base


def _read_case_zip(handler):
    """读取上传的 ZIP 原始字节，返回 (bytes, error)。"""
    content_type = handler.headers.get("Content-Type", "")
    if content_type.startswith("multipart/form-data"):
        fields, files, err = _parse_multipart(handler, max_bytes=CASE_MAX_BYTES + 1024 * 1024)
        if err:
            return None, err
        fobj = next(iter(files.get("file") or ()), None)
        if fobj is None:
            return None, "请选择要上传的 ZIP 文件"
        return fobj.file.read(), None
    try:
        length = int(handler.headers.get("Content-Length", "0"))
    except Exception:
        length = 0
    if length <= 0 or length > CASE_MAX_BYTES:
        return None, "上传内容为空或超过大小限制"
    return handler.rfile.read(length), None


def handle_post_case_check(handler, path):
    """只做结构检测，不落盘。"""
    user = _require_org_user(handler)
    if not user:
        return
    raw, err = _read_case_zip(handler)
    if err:
        return _json(handler, {"ok": False, "problems": [err]})
    _json(handler, _zip_case_report(raw))


def handle_post_case_upload(handler, path):
    """结构检测通过才保存学员归档 ZIP。"""
    user = _require_org_user(handler)
    if not user:
        return
    state = _load_state()
    if not _has_classroom_access(user, state):
        return _error(handler, "当前账号未获 FDE 课堂工作台授权", 403)
    raw, err = _read_case_zip(handler)
    if err:
        return _json(handler, {"ok": False, "problems": [err]})
    report = _zip_case_report(raw)
    if not report["ok"]:
        _json(handler, {"ok": False, "msg": "文件结构不符合要求，未上传", "report": report})
        return
    assignment = state.get("assignments", {}).get(user.get("username"), {})
    cid = "CASE-" + hashlib.sha1(("%s|%s" % (time.time_ns(), user.get("username"))).encode()).hexdigest()[:10].upper()
    case_dir = CLASSROOM_DIR / "cases"
    case_dir.mkdir(parents=True, exist_ok=True)
    (case_dir / (cid + ".zip")).write_bytes(raw)
    item = {"id": cid, "username": user.get("username"), "display_name": user.get("display_name"),
            "group": assignment.get("group", ""), "size": len(raw), "files": report["files"],
            "dirs": report["dirs"], "at": _now(), "ip": _client_ip(handler),
            "event_id": str(assignment.get("event_id") or "")}
    state.setdefault("case_uploads", []).append(item)
    _audit(state, user, "上传成果归档 ZIP", cid, None, {"files": report["files"], "size": len(raw)}, "结构检测通过")
    _save_state(state)
    _json(handler, {"ok": True, "case": item, "report": report})


QR_TARGETS = {
    # 每个码落到对应身份的注册/登录页，落地页按 role 参数切换界面
    "student": "/account/?role=student&next=%2Ffde-submit%2Fta%2F",
    "guest": "/fde-submit/ta/?as=guest",
    "ta": "/account/?role=ta&next=%2Ffde-submit%2Fta%2F%3Fas%3Dta",
    "site": "/account/join.html?role=site",
    "official": "/account/?role=official&next=%2Ffde-submit%2Fta%2F",
}
QR_SITE = "https://example.com"


def _guest_payload(state):
    """扫码进来的嘉宾：只给公域的助教/协作模块，不下发任何课堂内部数据。"""
    settings = state.get("settings", {})
    return {
        "ok": True, "mode": "guest",
        "user": {"username": "", "display_name": "嘉宾", "manager": False, "assistant": False,
                 "roles": [], "assignment": {}},
        "must_change_password": False,
        "settings": {"name": settings.get("name", ""), "file_tab": settings.get("file_tab", "文件共享")},
        "group_upload_enabled": False,
        "events": [], "rosters": {}, "assignments": {}, "student_profiles": {}, "outcomes": {},
        "fde_scores": [], "team_division": {}, "cert_mail": {}, "resources": [], "submissions": [],
        "faqs": state.get("faqs", []), "audit": [], "travel": [], "ta_points": {"rules": [], "entries": []},
        "collaboration_roles": COLLAB_ROLES,
        "principle": "所有组员均需带电脑进入 WorkBuddy 界面协作产出方案，仅每组派 1~2 名代表上台演讲分享组内共创成果。",
    }


def handle_get_qr(handler, path):
    """生成入口二维码：学员端 / 嘉宾端 / 助教端登录，以及小仁同学下载。"""
    user = _require_org_user(handler)
    if not user:
        return
    state = _load_state()
    if not _has_classroom_access(user, state):
        return _error(handler, "当前账号未获 FDE 课堂工作台授权", 403)
    params = up.parse_qs(up.urlparse(path).query)
    target = (params.get("target") or ["student"])[0].strip().lower()
    fmt = (params.get("format") or ["svg"])[0].strip().lower()
    if target == "scan":
        scode = (params.get("c") or [""])[0].strip().upper()
        if not scode:
            return _error(handler, "缺少扫码码", 400)
        url = QR_SITE + "/account/scan-group.html?c=" + scode
    elif target == "client":
        url = str(state.get("settings", {}).get("client_download_url", "")).strip()
        if not url:
            return _error(handler, "还没有填写小仁同学下载地址，请先在「课堂设置」里填好下载链接", 400)
    else:
        rel = QR_TARGETS.get(target)
        if not rel:
            return _error(handler, "不支持的二维码类型")
        url = QR_SITE + rel
    if segno is None:
        return _error(handler, "服务器缺少二维码库 segno", 503)
    qr = segno.make(url, error="m")
    buf = io.BytesIO()
    if fmt == "png":
        qr.save(buf, kind="png", scale=8, border=3, dark="#15265e")
        ctype = "image/png"
    else:
        qr.save(buf, kind="svg", scale=6, border=3, dark="#15265e", xmldecl=False)
        ctype = "image/svg+xml"
    data = buf.getvalue()
    handler.send_response(200)
    handler.send_header("Content-Type", ctype)
    handler.send_header("Content-Length", str(len(data)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(data)


ASSISTANT_ROLE = "助教"


def _resource_for_assistant(item, username, group):
    visibility = item.get("visibility", "all")
    target = str(item.get("target", ""))
    if visibility == "all":
        return True
    if visibility == "users":
        return username in [x.strip() for x in target.split(",") if x.strip()]
    if visibility == "group":
        return target == group
    return False


def _assistant_payload(state, user, assignment, group):
    """同事助教只能看到自己组的数据；同场的公域资料可以照常调用。"""
    username = user.get("username")
    assignments = state.get("assignments", {})
    roster = state.get("rosters", {})
    keep = ("id", "date", "time", "title", "topic", "address", "city", "days", "class_type", "class_label")
    own_events, names, eids = [], set(), []
    for ev in state.get("events", []):
        rows = [r for r in roster.get(ev.get("id"), []) if str(r.get("group", "")).strip() == group]
        if not rows:
            continue
        item = {k: ev.get(k) for k in keep if ev.get(k) is not None}
        item["counts"] = {"group_students": len(rows)}
        chats = [g for g in ev.get("group_chats", []) if not g.get("group") or g.get("group") == group]
        if chats:
            item["group_chats"] = chats
        own_events.append(item)
        eids.append(ev.get("id"))
        names.update(str(r.get("name", "")).strip() for r in rows)
    division = {}
    for eid in eids:
        rec = (state.get("team_division", {}) or {}).get(eid) or {}
        rows = [r for r in (rec.get("roles") or [])
                if not str(r.get("name", "")).strip() or str(r.get("name", "")).strip() in names]
        if rows:
            division[eid] = {"event_id": eid, "roles": rows, "source": rec.get("source", ""),
                             "updated_at": rec.get("updated_at", "")}
    cert = {}
    for eid in eids:
        rec = (state.get("cert_mail", {}) or {}).get(eid) or {}
        items = [x for x in (rec.get("items") or []) if str(x.get("group", "")).strip() == group]
        cert[eid] = {"batch": rec.get("batch", ""), "items": items, "qr_resource_id": rec.get("qr_resource_id", ""),
                     "qr_note": rec.get("qr_note", ""), "updated_at": rec.get("updated_at", "")}
    subs = []
    for m in _all_manifests():
        if str(m.get("group") or "").strip() != group:
            continue
        subs.append({"code": m.get("code"), "group": m.get("group"), "company": m.get("company"),
                     "leader": m.get("leader"), "owner_username": m.get("owner_username"),
                     "owner_name": m.get("owner_name"), "submitted_at": m.get("submitted_at"),
                     "file_count": len(m.get("files") or [])})
    return {
        "ok": True,
        "user": {"username": username, "display_name": user.get("display_name"), "manager": False,
                 "assistant": True, "roles": user.get("roles", []), "assignment": assignment},
        "must_change_password": username in state.get("force_password_change", []),
        "settings": state.get("settings", {}),
        "group_upload_enabled": _group_upload_open(state),
        "events": own_events,
        "references": REFERENCE_LINKS,
        "collaboration_roles": COLLAB_ROLES,
        "principle": "所有组员均需带电脑进入 WorkBuddy 界面协作产出方案，仅每组派 1~2 名代表上台演讲分享组内共创成果。",
        "rosters": {eid: [r for r in roster.get(eid, []) if str(r.get("group", "")).strip() == group] for eid in eids},
        "assignments": {u: a for u, a in assignments.items()
                        if str((a or {}).get("group", "")).strip() == group},
        "student_profiles": {k: v for k, v in state.get("student_profiles", {}).items()
                             if str(v.get("name", "")).strip() in names},
        "outcomes": {k: v for k, v in state.get("outcomes", {}).items()
                     if str((v or {}).get("group", "")).strip() == group and (v or {}).get("event_id") in eids},
        "fde_scores": [v for v in state.get("fde_scores", {}).values()
                       if str((v or {}).get("group", "")).strip() == group and (v or {}).get("event_id") in eids],
        "team_division": division,
        "cert_mail": cert,
        "resources": [x for x in state.get("resources", []) if _resource_for_assistant(x, username, group)],
        "submissions": subs,
        "faqs": state.get("faqs", []),
        "travel": [x for x in state.get("travel", []) if x.get("created_by") == username],
        "ta_points": {"rules": [], "entries": []},
        "audit": [],
    }


def _owner_usernames():
    return {"owner"}


def _official_payload(payload, username):
    """官方人员=助教同功能，但看不到管理员本人的行程费用与考试分，只保留自己创建的记录。"""
    payload["official"] = True
    payload["travel"] = [x for x in payload.get("travel", []) if x.get("created_by") == username]
    payload["audit"] = [a for a in payload.get("audit", []) if a.get("operator") == username]
    payload["fde_scores"] = [
        v for v in payload.get("fde_scores", [])
        if str((v or {}).get("username", "")).lower() not in _owner_usernames()
        and "管理员" not in str((v or {}).get("name", ""))
    ]
    return payload


def _site_payload(state, user, assignment):
    """场地工作人员：只看注册时选的那一个场次，但该场次的学员信息是全量的。"""
    eid = str(assignment.get("event_id", "")).strip()
    events = [e for e in state.get("events", []) if eid and e.get("id") == eid]
    roster = state.get("rosters", {}).get(eid, []) if eid else []
    names = {str(r.get("name", "")).strip() for r in roster}
    profiles = {k: v for k, v in state.get("student_profiles", {}).items()
                if str(v.get("name", "")).strip() in names}
    outcomes = {k: v for k, v in state.get("outcomes", {}).items()
                if str((v or {}).get("event_id", "")) == eid}
    scores = [v for v in state.get("fde_scores", {}).values()
              if str((v or {}).get("event_id", "")) == eid]
    division = {}
    if eid and (state.get("team_division", {}) or {}).get(eid):
        division[eid] = state["team_division"][eid]
    settings = state.get("settings", {})
    return {
        "ok": True, "mode": "site",
        "user": {"username": user.get("username"), "display_name": user.get("display_name"),
                 "manager": False, "assistant": False, "classroom_role": SITE_ROLE,
                 "roles": user.get("roles", []), "assignment": assignment},
        "must_change_password": False,
        "settings": {"name": settings.get("name", ""), "file_tab": settings.get("file_tab", "文件共享")},
        "group_upload_enabled": "site" in _upload_tokens(state),
        "events": events,
        "references": REFERENCE_LINKS,
        "collaboration_roles": COLLAB_ROLES,
        "principle": "所有组员均需带电脑进入 WorkBuddy 界面协作产出方案，仅每组派 1~2 名代表上台演讲分享组内共创成果。",
        "rosters": {eid: roster} if eid else {},
        "student_profiles": profiles,
        "outcomes": outcomes,
        "fde_scores": scores,
        "team_division": division,
        "cert_mail": {},
        "resources": [x for x in state.get("resources", [])
                      if str(x.get("event_id") or "") in ("", eid)],
        "submissions": [],
        "faqs": state.get("faqs", []),
        "notices": state.get("notices", []),
        "travel": [], "ta_points": {"rules": [], "entries": []}, "audit": [],
    }


def handle_get_classroom(handler, path):
    state = _load_state()
    if _GRP is not None:
        try:
            _GRP.enrich_events(state)
        except Exception:
            pass
    _qs = up.parse_qs(up.urlparse(path).query)
    if (_qs.get("as") or [""])[0].strip().lower() == "guest":
        # 扫码嘉宾：不登录也只下发公域助教模块，不含任何课堂内部数据
        return _json(handler, _guest_payload(state))
    user = _require_org_user(handler)
    if not user:
        return
    if not _has_classroom_access(user, state):
        return _error(handler, "当前账号未获 FDE 课堂工作台授权", 403)
    manager = _is_manager(user, state)
    username = user.get("username")
    assignment = state.get("assignments", {}).get(username, {})
    _rules_before = len(((state.get("ta_points") or {}).get("rules") or []))
    points_payload = _points_bucket(state)
    _points_changed = len(points_payload.get("rules") or []) != _rules_before
    assistant_group = str(assignment.get("group", "")).strip()
    if not manager and _role_of(assignment) == ASSISTANT_ROLE and assistant_group:
        return _json(handler, _assistant_payload(state, user, assignment, assistant_group))
    if _role_of(assignment) == SITE_ROLE:
        return _json(handler, _site_payload(state, user, assignment))
    upload_open = str(state.get("settings", {}).get("group_upload_enabled", "1")) not in ("0", "false", "off", "")
    if not manager:
        # 学员端只保留与本人相关的内容：我的场次、本组可见文件、我的提交
        mine_events = _student_events(state, assignment, username)
        payload = {
            "ok": True,
            "user": {"username": username, "display_name": user.get("display_name"), "manager": False,
                     "roles": user.get("roles", []), "assignment": assignment},
            "must_change_password": username in state.get("force_password_change", []),
            "settings": {"name": state.get("settings", {}).get("name", ""), "file_tab": state.get("settings", {}).get("file_tab", "文件共享")},
            "group_upload_enabled": upload_open,
            "events": mine_events,
            "rosters": {eid: [{"name": r.get("name"), "group": r.get("group"), "status": r.get("status")} for r in rows if r.get("username") == username]
                        for eid, rows in state.get("rosters", {}).items()},
            "submissions": _list_submissions(user),
            "resources": [x for x in state.get("resources", []) if _resource_visible(user, x, state)],
            "fde_scores": [v for v in state.get("fde_scores", {}).values() if v.get("username") == username],
            "faqs": [{"id": f.get("id"), "q": f.get("q"), "a": f.get("a"), "tag": f.get("tag", "")} for f in state.get("faqs", [])],
        }
        return _json(handler, payload)
    payload = {
        "ok": True,
        "user": {"username": username, "display_name": user.get("display_name"), "manager": manager,
                 "classroom_role": str(assignment.get("classroom_role", "")).strip(),
                 "roles": user.get("roles", []), "assignment": assignment},
        "must_change_password": username in state.get("force_password_change", []),
        "settings": state.get("settings", {}),
        "upload_tokens": sorted(_upload_tokens(state)),
        "case_sample_url": "/account/workbuddy-case-archive.zip",
        "events": state.get("events", []),
        "references": REFERENCE_LINKS,
        "archive_prompt": ARCHIVE_PROMPT,
        "transit_cats": TRANSIT_CAT_LABEL,
        "transit_city_cats": TRANSIT_CITY_CATS,
        "transit_city_labels": TRANSIT_CITY_LABEL,
        "collaboration_roles": COLLAB_ROLES,
        "principle": "所有组员均需带电脑进入 WorkBuddy 界面协作产出方案，仅每组派 1~2 名代表上台演讲分享组内共创成果。",
        "submissions": _list_submissions(user),
        "resources": [x for x in state.get("resources", []) if _resource_visible(user, x, state)],
    }
    if manager:
        payload.update({
            "assignments": state.get("assignments", {}),
            "rosters": state.get("rosters", {}),
            "student_profiles": state.get("student_profiles", {}),
            "outcomes": state.get("outcomes", {}),
            "audit": list(reversed(state.get("audit", [])[-500:])),
            "imports": list(reversed(state.get("imports", [])[-100:])),
            "travel": state.get("travel", []),
            "ta_points": points_payload,
            "cert_mail": state.get("cert_mail", {}),
            "fde_scores": list(state.get("fde_scores", {}).values()),
            "team_division": state.get("team_division", {}),
            "notices": state.get("notices", []),
        "faqs": state.get("faqs", []),
        })
        if _role_of(assignment) == OFFICIAL_ROLE:
            payload = _official_payload(payload, username)
    else:
        visible_events = []
        own_group = assignment.get("group")
        for event in state.get("events", []):
            if not event.get("restricted") or username in event.get("student_usernames", []) or own_group in event.get("groups", []):
                visible_events.append(event)
        payload["events"] = visible_events
        payload["rosters"] = {eid: [r for r in rows if r.get("username") == username]
                              for eid, rows in state.get("rosters", {}).items()}
        payload["travel"] = [x for x in state.get("travel", []) if x.get("created_by") == username]
    if _points_changed:
        _save_state(state)
    _json(handler, payload)


MASTER_VIEWER = "owner"


def _all_manifests():
    rows = []
    if not UPLOAD_DIR.exists():
        return rows
    for folder in UPLOAD_DIR.glob("FDE-WEB-*"):
        path = folder / "MANIFEST.json"
        if not path.is_file():
            continue
        try:
            rows.append(json.loads(path.read_text(encoding="utf-8")))
        except Exception:
            continue
    return rows


def handle_get_master_table(handler, path):
    """全量数据总表：把所有人输入的数据汇总成一张表，仅管理员本人可见。"""
    user = _require_org_user(handler)
    if not user:
        return
    state = _load_state()
    if not _has_classroom_access(user, state):
        return _error(handler, "当前账号未获 FDE 课堂工作台授权", 403)
    if str(user.get("username", "")).strip().lower() != MASTER_VIEWER:
        return _error(handler, "全量数据总表仅管理员本人可见", 403)
    _json(handler, _master_payload(state))


def _master_payload(state):
    """把所有人输入的数据汇总成一张总表（无权限判断，由调用方把关）。"""
    events = sorted(state.get("events", []), key=lambda e: str(e.get("date", "")))
    assignments = state.get("assignments", {})
    scores = state.get("fde_scores", {})
    division = state.get("team_division", {})
    cert = state.get("cert_mail", {})
    uploads = {}
    for r in state.get("resources", []):
        key = (str(r.get("event_id") or ""), str(r.get("issued_by") or ""))
        uploads[key] = uploads.get(key, 0) + 1
    subs = {}
    for m in _all_manifests():
        subs.setdefault(str(m.get("owner_username") or ""), []).append(m)
    rows = []
    for ev in events:
        eid = ev.get("id")
        roles = {str(r.get("name", "")).strip(): str(r.get("role", "")).strip()
                 for r in ((division.get(eid) or {}).get("roles") or []) if r.get("name")}
        cert_items = {str(x.get("name", "")).strip(): x for x in ((cert.get(eid) or {}).get("items") or [])}
        seen = set()
        for p in state.get("rosters", {}).get(eid, []):
            name = str(p.get("name", "")).strip()
            uname = str(p.get("username", "")).strip()
            seen.add(uname or name)
            a = assignments.get(uname, {})
            rec = scores.get("%s|%s" % (eid, uname), {})
            ci = cert_items.get(name) or {}
            mine = subs.get(uname, []) if uname else []
            rows.append({
                "event_id": eid, "event_date": ev.get("date", ""), "event_city": ev.get("city", ""),
                "event_title": ev.get("title", ""),
                "group": p.get("group", "") or a.get("group", ""),
                "name": name, "username": uname,
                "classroom_role": a.get("classroom_role", "学员"),
                "collaboration_role": a.get("collaboration_role", ""),
                "team_roles": roles.get(name, ""),
                "fde_score": rec.get("score", ""),
                "uploads": uploads.get((str(eid), uname), 0),
                "submissions": len(mine),
                "submitted_files": sum(len(m.get("files") or []) for m in mine),
                "cert_case": ci.get("case", ""), "cert_status": ci.get("status", ""),
                "status": p.get("status", ""),
            })
        # 录了分数却没进名册的人也要采集，避免漏数
        for key, rec in scores.items():
            if not str(key).startswith("%s|" % eid):
                continue
            uname = str(key).split("|", 1)[1]
            if uname in seen:
                continue
            a = assignments.get(uname, {})
            rows.append({
                "event_id": eid, "event_date": ev.get("date", ""), "event_city": ev.get("city", ""),
                "event_title": ev.get("title", ""), "group": a.get("group", ""),
                "name": a.get("display_name", "") or uname, "username": uname,
                "classroom_role": a.get("classroom_role", ""), "collaboration_role": a.get("collaboration_role", ""),
                "team_roles": "", "fde_score": rec.get("score", ""),
                "uploads": uploads.get((str(eid), uname), 0),
                "submissions": len(subs.get(uname, [])), "submitted_files": 0,
                "cert_case": "", "cert_status": "", "status": "非名册",
            })
    numeric = []
    for r in rows:
        try:
            numeric.append((float(r["fde_score"]), r))
        except Exception:
            pass
    best = max(numeric, key=lambda x: x[0]) if numeric else None
    totals = {
        "events": len(events),
        "people": len(rows),
        "scored": len(numeric),
        "avg": round(sum(v for v, _ in numeric) / len(numeric), 1) if numeric else "",
        "max": best[0] if best else "",
        "max_name": best[1]["name"] if best else "",
        "uploads": sum(r["uploads"] for r in rows),
        "submissions": sum(r["submissions"] for r in rows),
        "submitted_files": sum(r["submitted_files"] for r in rows),
        "cert_items": sum(len((v or {}).get("items") or []) for v in cert.values()),
        "team_roles": sum(len((v or {}).get("roles") or []) for v in division.values()),
        "audit_records": len(state.get("audit", [])),
        "travel_records": len(state.get("travel", [])),
    }
    return {
        "ok": True, "generated_at": _now(), "rows": rows, "totals": totals,
        "events": [{"id": e.get("id"), "date": e.get("date"), "city": e.get("city"), "title": e.get("title")} for e in events],
    }


def handle_post_fde_score(handler, path):
    """FDE 认证测试分：学员只能录入自己的分数，助教端全量接收后排序。"""
    user = _require_org_user(handler)
    if not user:
        return
    state = _load_state()
    if not _has_classroom_access(user, state):
        return _error(handler, "当前账号未获 FDE 课堂工作台授权", 403)
    body = _read_json_body(handler)
    manager = _is_manager(user, state)
    username = str(user.get("username", ""))
    target = _score_text(body.get("username"), 64) or username
    if not manager and target != username:
        return _error(handler, "学员只能录入自己的 FDE 测试分", 403)
    event_id = _score_text(body.get("event_id"), 64)
    event = next((e for e in state.get("events", []) if e.get("id") == event_id), None)
    if not event:
        return _error(handler, "场次不存在")
    assignment = state.get("assignments", {}).get(username, {})
    if not manager:
        visible = {e["id"] for e in _student_events(state, assignment, username)}
        if event_id not in visible:
            return _error(handler, "该场次不在你的场次范围内", 403)
    score = _score_text(body.get("score"), 12)
    if score and not re.fullmatch(r"\d{1,3}(\.\d{1,2})?", score) and score not in ("缺考", "未考"):
        return _error(handler, "请填数字分数（如 86 或 86.5）")
    book = state.get("fde_scores")
    if not isinstance(book, dict):
        book = {}
    key = f"{event_id}|{target}"
    before = book.get(key)
    reason = _score_text(body.get("reason"), 200)
    if not score:
        if before:
            book.pop(key, None)
            state["fde_scores"] = book
            _audit(state, user, "清除 FDE 测试分", key, before, None, reason)
            _save_state(state)
        return _json(handler, {"ok": True, "removed": True})
    roster_row = next((r for r in state.get("rosters", {}).get(event_id, []) if str(r.get("username") or "") == target), None)
    name = (roster_row or {}).get("name") or (user.get("display_name") if target == username else "") or target
    group = (roster_row or {}).get("group") or assignment.get("group", "")
    record = {"event_id": event_id, "username": target, "name": name, "group": group,
              "score": score, "at": _now(), "by": username}
    book[key] = record
    state["fde_scores"] = book
    _audit(state, user, "录入 FDE 测试分", key, before, record, reason)
    _save_state(state)
    _json(handler, {"ok": True, "fde_score": record})


def handle_post_faq(handler, path):
    """常见问答：助教增删改，学员只读。"""
    user = _require_manager(handler)
    if not user:
        return
    body = _read_json_body(handler)
    action = body.get("action")
    if action not in {"add", "update", "del"}:
        return _error(handler, "操作无效")
    state = _load_state()
    faqs = state.setdefault("faqs", [])
    reason = _score_text(body.get("reason"), 200)
    if action in {"add", "update"}:
        q = _score_text(body.get("q"), 300)
        a = _score_text(body.get("a"), 6000)
        tag = _score_text(body.get("tag"), 40)
        if not q or not a:
            return _error(handler, "问题和回答都不能为空")
    if action == "add":
        item = {"id": "FAQ-" + hashlib.sha1(f"{time.time_ns()}".encode()).hexdigest()[:8].upper(),
                "q": q, "a": a, "tag": tag, "created_at": _now(), "updated_at": _now(), "updated_by": user.get("username")}
        faqs.append(item)
        _audit(state, user, "新增常见问答", item["id"], None, item, reason)
        _save_state(state)
        return _json(handler, {"ok": True, "faq": item})
    target = _score_text(body.get("id"), 64)
    item = next((x for x in faqs if x.get("id") == target), None)
    if not item:
        return _error(handler, "问答不存在", 404)
    before = json.loads(json.dumps(item, ensure_ascii=False))
    if action == "del":
        faqs.remove(item)
        _audit(state, user, "删除常见问答", target, before, None, reason)
        _save_state(state)
        return _json(handler, {"ok": True, "removed": True})
    item.update({"q": q, "a": a, "tag": tag, "updated_at": _now(), "updated_by": user.get("username")})
    _audit(state, user, "修改常见问答", target, before, item, reason)
    _save_state(state)
    _json(handler, {"ok": True, "faq": item})


def handle_post_settings(handler, path):
    user = _require_manager(handler)
    if not user:
        return
    body = _read_json_body(handler)
    state = _load_state()
    before = dict(state.get("settings", {}))
    for key in ("name", "file_tab", "status", "reward_contact", "reward_note", "group_upload_enabled", "group_count", "client_download_url"):
        if key in body and str(body[key]).strip():
            state["settings"][key] = str(body[key]).strip()[:80]
    if "group_upload_enabled" in body:
        state["settings"]["group_upload_enabled"] = ",".join(
            t for t in UPLOAD_TOKENS if t in _upload_tokens_from(body.get("group_upload_enabled"))
        )
    _audit(state, user, "更新课堂设置", "settings", before, state["settings"], body.get("reason", ""))
    _save_state(state)
    _json(handler, {"ok": True, "settings": state["settings"]})


def handle_post_assign(handler, path):
    user = _require_manager(handler)
    if not user:
        return
    body = _read_json_body(handler)
    username = str(body.get("username", "")).strip()
    if not username:
        return _error(handler, "缺少用户名")
    state = _load_state()
    before = state["assignments"].get(username)
    after = {
        "display_name": str(body.get("display_name", "")).strip(),
        "classroom_role": ROLE_ALIASES.get(str(body.get("classroom_role", "学员")).strip(), str(body.get("classroom_role", "学员")).strip()),
        "collaboration_role": str(body.get("collaboration_role", "")).strip(),
        "group": str(body.get("group", "")).strip(),
    }
    keep_event = str(body.get("event_id", "") or (before or {}).get("event_id", "")).strip()
    if keep_event:
        after["event_id"] = keep_event
    if str((before or {}).get("wechat", "")).strip():
        after["wechat"] = before["wechat"]
    if after["collaboration_role"] and after["collaboration_role"] not in COLLAB_ROLES:
        return _error(handler, "协作角色不在允许范围内")
    state["assignments"][username] = after
    _audit(state, user, "调整课堂角色", username, before, after, body.get("reason", ""))
    _save_state(state)
    _json(handler, {"ok": True, "assignment": after})


TEAM_DIVISION_ROLES = ("组长·主讲汇报", "业务实操员", "SOP·流程方案", "PPT 制作")


def handle_post_team_division(handler, path):
    """按场次记录本组团队分工（组长/SOP/实操/PPT 等），一场一份。"""
    user = _require_manager(handler)
    if not user:
        return
    body = _read_json_body(handler)
    event_id = str(body.get("event_id", "")).strip()
    if not event_id:
        return _error(handler, "缺少场次")
    state = _load_state()
    if not any(e.get("id") == event_id for e in state.get("events", [])):
        return _error(handler, "场次不存在")
    before = state.get("team_division", {}).get(event_id)
    rows = []
    for item in (body.get("roles") or []):
        if not isinstance(item, dict):
            continue
        role = str(item.get("role", "")).strip()[:40]
        name = str(item.get("name", "")).strip()[:40]
        note = str(item.get("note", "")).strip()[:120]
        if not role and not name:
            continue
        rows.append({"role": role, "name": name, "note": note})
    after = {
        "event_id": event_id,
        "roles": rows,
        "source": str(body.get("source", "")).strip()[:120],
        "updated_at": _now(),
        "updated_by": user.get("username", ""),
    }
    state.setdefault("team_division", {})[event_id] = after
    _audit(state, user, "记录本场团队分工", event_id, before, after, body.get("reason", ""))
    _save_state(state)
    _json(handler, {"ok": True, "team_division": after})


_PLACEHOLDER_HINTS = ("待定", "待通知", "等官方", "待确认", "暂无", "未知", "待补", "稍后公布", "tbd", "n/a")


def _is_placeholder(value):
    """「地址待定」「等官方通知」这类占位值，视为空白，允许被真实信息替换。"""
    t = str(value or "").strip().lower()
    if not t:
        return True
    return any(hint in t for hint in _PLACEHOLDER_HINTS)


def _same_value(key, a, b):
    a, b = str(a or "").strip(), str(b or "").strip()
    if a == b:
        return True
    if key == "date":
        return _norm_date(a) == _norm_date(b)
    if key in ("address", "city"):
        return _same_place(_norm_place(a), _norm_place(b))
    return _norm_place(a) == _norm_place(b)


def _merge_event_field(event, key, value, source, report):
    """只补空白，不覆盖已有值；值不一样就记冲突留痕。"""
    if isinstance(value, (list, tuple)):
        incoming = [str(v).strip() for v in value if str(v).strip()]
        if not incoming:
            return
        current = event.get(key)
        current_list = current if isinstance(current, list) else ([str(current)] if current else [])
        added = [v for v in incoming if v not in current_list]
        if added:
            event[key] = current_list + added
            report["filled"].append({"field": key, "value": added})
        return
    value = str(value or "").strip()
    if not value:
        return
    current = str(event.get(key, "") or "").strip()
    if not current:
        event[key] = value
        report["filled"].append({"field": key, "value": value})
        return
    if _is_placeholder(current) and not _is_placeholder(value):
        event[key] = value
        report["filled"].append({"field": key, "value": value, "replaced_placeholder": current})
        return
    if _same_value(key, current, value):
        return
    report["conflicts"].append({"field": key, "keep": current, "incoming": value})
    log = list(event.get("conflicts") or [])
    log.append({"at": _now(), "field": key, "keep": current, "incoming": value, "source": source or ""})
    event["conflicts"] = log[-20:]


def _upsert_event(state, values, source="", report=None, force_event=None):
    """同一场（日期+场地一致）复用预设场次：不改 id、不改表名、只补空白；日期或场地真的不同才新建。"""
    report = report if report is not None else {"filled": [], "conflicts": [], "reused": False}
    raw_date = str(values.get("date", "")).strip()
    raw_address = str(values.get("address", "")).strip()
    raw_city = str(values.get("city", "")).strip()
    raw_title = str(values.get("title", "")).strip()
    ndate = _norm_date(raw_date)
    city = raw_city or _event_city(raw_address, raw_title)

    existing = force_event if force_event is not None else _match_event(state, raw_date, raw_address, city, raw_title)
    is_new = existing is None
    report["reused"] = not is_new
    if is_new:
        event = {"id": _event_id(ndate or raw_date, raw_address or raw_city or raw_title), "created_at": _now()}
        report["created"] = True
        if ndate:
            event["date"] = ndate
    else:
        event = existing
        report["created"] = False
        tag = " | ".join(x for x in (raw_date, raw_address or raw_city, raw_title) if x)
        if tag:
            aliases = list(event.get("aliases") or [])
            if tag not in aliases:
                event["aliases"] = (aliases + [tag])[-8:]

    for key in ("date", "time", "address", "city", "topic", "group", "group_count", "days", "class_type"):
        if key == "date":
            _merge_event_field(event, "date", ndate or raw_date, source, report)
        else:
            _merge_event_field(event, key, values.get(key, ""), source, report)
    if not str(event.get("city", "")).strip() and city:
        _merge_event_field(event, "city", city, source, report)
    # 表名强制走现有格式：新建时按城市生成，已有场次一律不动
    if not str(event.get("title", "")).strip():
        event["title"] = _standard_event_title(event.get("city") or city)
    if raw_title:
        aliases = list(event.get("aliases") or [])
        if raw_title not in aliases:
            event["aliases"] = (aliases + [raw_title])[-8:]
    for key in ("teachers", "assistants", "agenda"):
        _merge_event_field(event, key, values.get(key), source, report)
    event["source"] = source or event.get("source", "")
    event["updated_at"] = _now()
    if is_new:
        state["events"].append(event)
    return event


def _unique_username(db, base, display_name):
    candidate = base
    n = 2
    while True:
        row = db.one("SELECT display_name FROM users WHERE username=?", (candidate,))
        if not row or (row["display_name"] or "").strip() == display_name.strip():
            return candidate, bool(row)
        candidate = f"{base}{n}"
        n += 1


def _register_students(state, event, records, operator):
    results = []
    if _ORG is None:
        return [{"ok": False, "msg": "认证模块未加载"}]
    db = _ORG._db()
    org_id = _ORG._org_id(db)
    if not org_id:
        return [{"ok": False, "msg": "组织不存在"}]
    roster = state["rosters"].setdefault(event["id"], [])
    existing_keys = {(r.get("name"), r.get("phone"), r.get("group")) for r in roster if r.get("status") != "removed"}
    for rec in records:
        name = str(rec.get("name", "")).strip()
        if not name:
            continue
        group = str(rec.get("group", "")).strip()
        phone = str(rec.get("phone", "")).strip()
        key = (name, phone, group)
        username_base = _chinese_initials(name) + _date_digits(rec.get("date") or event.get("date"))
        username, existed = _unique_username(db, username_base, name)
        create_result = {"ok": True, "username": username, "existing": existed}
        if not existed:
            create_result = _ORG.OA.admin_create_user(
                db, org_id, username=username, password=DEFAULT_PASSWORD,
                display_name=name, phone=phone, email=str(rec.get("email", "")),
                company=str(rec.get("company", "")), job_title="FDE 学员",
                role_code="fde_student", operator=operator.get("username", "classroom"),
            )
            if create_result.get("ok"):
                state["force_password_change"].append(username)
        if key not in existing_keys:
            roster_row = {
                "id": "STU-" + hashlib.sha1(f"{event['id']}|{name}|{phone}|{time.time_ns()}".encode()).hexdigest()[:10].upper(),
                "username": username, "name": name, "group": group, "phone": phone,
                "email": str(rec.get("email", "")), "company": str(rec.get("company", "")),
                "all_fields": rec.get("all_fields", {}), "status": "active",
                "created_at": _now(), "source": "roster_import",
            }
            roster.append(roster_row)
            state["assignments"].setdefault(username, {
                "display_name": name, "classroom_role": "学员",
                "collaboration_role": "", "group": group,
            })
            existing_keys.add(key)
            _audit(state, operator, "导入学员", roster_row["id"], None, roster_row, "名单表自动导入")
        current_row = next((r for r in roster if r.get("name") == name and r.get("phone") == phone and r.get("group") == group and r.get("status") != "removed"), None)
        if current_row:
            _sync_student_profile(state, current_row, event["id"])
        results.append({"name": name, "username": username, **create_result})
    state["force_password_change"] = sorted(set(state["force_password_change"]))
    return results


def handle_post_event_intake(handler, path):
    """多模态录入场次：文字/图片 OCR → 提炼字段 → 已有本场就补空、没有才按标准格式新建。"""
    user = _require_manager(handler)
    if not user:
        return
    ctype = str(handler.headers.get("Content-Type") or "").lower()
    text = ""
    force_event_id = ""
    filename = ""
    if "multipart/form-data" in ctype:
        fields, files, err = _parse_multipart(handler)
        if err:
            return _error(handler, err)
        text = str(fields.get("text", "") or "")
        force_event_id = str(fields.get("event_id", "") or "").strip()
        fobj = next(iter(files.get("file") or ()), None)
        if fobj is not None:
            filename = fobj.filename or ""
            raw = fobj.file.read()
            ext = Path(filename).suffix.lower()
            if ext in {".png", ".jpg", ".jpeg", ".webp", ".bmp"}:
                try:
                    text = _ocr_image(raw, ext or ".png")
                except Exception as exc:
                    return _error(handler, f"图片识别失败：{exc}", 500)
            elif ext in {".txt", ".md", ".csv", ".json"}:
                text = raw.decode("utf-8", "ignore")
            else:
                return _error(handler, "只支持图片（截图/海报/通知）或 txt/md 文本")
    else:
        body = _read_json_body(handler)
        text = str(body.get("text", "") or "")
        force_event_id = str(body.get("event_id", "") or "").strip()
    if not str(text).strip():
        return _error(handler, "没有可识别的文字，请上传图片或粘贴场次信息")

    parsed = _extract_event_fields(text)
    state = _load_state()
    force_event = None
    if force_event_id:
        force_event = next((e for e in state.get("events", []) if e.get("id") == force_event_id), None)
        if force_event is None:
            return _error(handler, "指定的场次不存在", 404)

    report = {"filled": [], "conflicts": [], "reused": False, "created": False}
    event = _upsert_event(state, parsed, "event_intake", report=report, force_event=force_event)
    reason = str(parsed.get("raw_text", ""))[:120].replace("\n", " ")
    if report["created"]:
        _audit(state, user, "新建场次（标准格式）", event["id"], None, event, reason)
    else:
        _audit(state, user, "补录场次信息（只补空白）", event["id"], None, {"filled": report["filled"],
                                    "conflicts": report["conflicts"]}, reason)
    _save_state(state)
    _json(handler, {
        "ok": True,
        "created": report["created"],
        "reused": report["reused"],
        "matched_by": ("指定场次" if force_event is not None else ("日期+场地一致" if report["reused"] else "新场次")),
        "event": {k: event.get(k) for k in ("id", "date", "time", "city", "address", "title", "topic",
                                            "teachers", "assistants", "group_count", "source", "updated_at")},
        "filled": report["filled"],
        "conflicts": report["conflicts"],
        "missing": _missing_event_fields(event),
        "source_file": filename,
    })


def handle_post_import(handler, path):
    user = _require_manager(handler)
    if not user:
        return
    fields, files, err = _parse_multipart(handler)
    if err:
        return _error(handler, err)
    kind = fields.get("kind", "roster")
    fobj = next(iter(files.get("file") or ()), None)
    if fobj is None:
        return _error(handler, "请选择文件")
    raw = fobj.file.read()
    ext = Path(fobj.filename or "").suffix.lower()
    state = _load_state()
    result = {"kind": kind, "filename": fobj.filename, "at": _now(), "operator": user.get("username")}
    if ext in {".png", ".jpg", ".jpeg", ".webp"}:
        try:
            text = _ocr_image(raw, ext)
        except Exception as exc:
            return _error(handler, f"图片识别失败：{exc}", 500)
        if kind == "travel":
            parsed = _parse_travel_ocr(text)
            doc_id = "DOC-" + hashlib.sha1(f"{time.time_ns()}|{fobj.filename}".encode()).hexdigest()[:10].upper()
            travel_doc_dir = CLASSROOM_DIR / "travel_docs"
            travel_doc_dir.mkdir(parents=True, exist_ok=True)
            saved_doc = travel_doc_dir / f"{doc_id}{ext}"
            saved_doc.write_bytes(raw)
            parsed.update({
                "id": "TRV-" + hashlib.sha1(f"{time.time_ns()}|{fobj.filename}".encode()).hexdigest()[:10].upper(),
                "created_at": _now(), "created_by": user.get("username"), "source_file": fobj.filename,
                "event_id": fields.get("event_id", "").strip(),
                "document": {"id": doc_id, "saved_as": saved_doc.name, "original_name": fobj.filename,
                             "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()},
            })
            parsed["reminders"] = _travel_reminders(parsed)
            state["travel"].append(parsed)
            result.update({"travel": parsed, "travel_id": parsed["id"]})
            _audit(state, user, "图片识别出行行程", parsed["id"], None, parsed, fobj.filename)
        else:
            parsed = _parse_ocr_text(text)
            event = _upsert_event(state, parsed, "image_ocr")
            result.update({"ocr": parsed, "event_id": event["id"], "event_title": event.get("title", ""),
                           "event_date": event.get("date", "")})
            _audit(state, user, "图片识别场次", event["id"], None, event, fobj.filename)
    elif ext == ".xlsx":
        try:
            records, mapping, ambiguous = _table_records(_xlsx_rows(raw))
        except Exception as exc:
            return _error(handler, f"表格解析失败：{exc}")
        owner_rows = [r for r in records if "管理员" in json.dumps(r, ensure_ascii=False)]
        selected = owner_rows or records
        event_values = {}
        for key in ("date", "time", "address", "topic", "group"):
            vals = [str(r.get(key, "")).strip() for r in selected if str(r.get(key, "")).strip()]
            if vals:
                event_values[key] = vals[0]
        event_values["assistants"] = sorted({str(r.get("assistant", "")).strip() for r in selected if r.get("assistant")}) or ["管理员"]
        event_values["teachers"] = sorted({str(r.get("teacher", "")).strip() for r in selected if r.get("teacher")})
        event = _upsert_event(state, event_values, "xlsx_" + kind)
        event["counts"] = {
            "student_total": len({(str(r.get("name", "")).strip(), str(r.get("phone", "")).strip()) for r in records if r.get("name")}),
            "assistant_total": len({str(r.get("assistant", "")).strip() for r in records if r.get("assistant")}),
            "teacher_total": len({str(r.get("teacher", "")).strip() for r in records if r.get("teacher")}),
            "ye_ping_group": len({(str(r.get("name", "")).strip(), str(r.get("phone", "")).strip()) for r in selected if r.get("name")}),
        }
        registrations = []
        if kind == "roster" and not ambiguous:
            registrations = _register_students(state, event, selected, user)
        result.update({
            "event_id": event["id"], "event_title": event.get("title", ""),
            "event_date": event.get("date", ""),
            "matched_rows": len(selected), "owner_rows": len(owner_rows),
            "mapping": mapping, "ambiguous": ambiguous,
            "registrations": registrations,
            "preview": selected[:30],
        })
        _audit(state, user, "导入名单表" if kind == "roster" else "导入助教报名表", event["id"], None,
               {"rows": len(selected), "registrations": len(registrations)}, fobj.filename)
    else:
        return _error(handler, "支持 xlsx、png、jpg、jpeg、webp")
    state["imports"].append(result)
    _save_state(state)
    _json(handler, {"ok": True, **result})


def handle_post_roster_change(handler, path):
    user = _require_manager(handler)
    if not user:
        return
    body = _read_json_body(handler)
    event_id = str(body.get("event_id", "")).strip()
    action = body.get("action")
    reason = str(body.get("reason", "")).strip()
    if not event_id or action not in {"add", "update", "remove"}:
        return _error(handler, "场次或操作无效")
    state = _load_state()
    roster = state["rosters"].setdefault(event_id, [])
    before = None
    if action == "add":
        data = body.get("student") or {}
        if not str(data.get("name", "")).strip():
            return _error(handler, "学员姓名不能为空")
        row = {
            "id": "STU-" + hashlib.sha1(f"{event_id}|{time.time_ns()}".encode()).hexdigest()[:10].upper(),
            "name": str(data.get("name", "")).strip(), "username": str(data.get("username", "")).strip(),
            "group": str(data.get("group", "")).strip(), "phone": str(data.get("phone", "")).strip(),
            "email": str(data.get("email", "")).strip(), "company": str(data.get("company", "")).strip(),
            "guest_type": str(data.get("guest_type", "")).strip(),
            "all_fields": data.get("all_fields", {}), "status": "active", "created_at": _now(), "source": "manual",
        }
        roster.append(row)
        after, target = row, row["id"]
    else:
        target = str(body.get("student_id", "")).strip()
        row = next((r for r in roster if r.get("id") == target), None)
        if not row:
            return _error(handler, "学员记录不存在", 404)
        before = json.loads(json.dumps(row, ensure_ascii=False))
        if action == "remove":
            row["status"] = "removed"
            row["removed_at"] = _now()
        else:
            data = body.get("student") or {}
            for key in ("name", "username", "group", "phone", "email", "company", "guest_type", "all_fields"):
                if key in data:
                    row[key] = data[key] if key == "all_fields" else str(data[key]).strip()
            row["updated_at"] = _now()
        after = row
    if action != "remove":
        _sync_student_profile(state, after, event_id)
    _audit(state, user, {"add": "现场新增学员", "update": "现场修改学员", "remove": "现场移出学员"}[action],
           target, before, after, reason)
    _save_state(state)
    _json(handler, {"ok": True, "student": after})


def handle_post_outcome(handler, path):
    user = _require_manager(handler)
    if not user:
        return
    body = _read_json_body(handler)
    event_id = str(body.get("event_id", "")).strip()
    group = str(body.get("group", "")).strip()
    team_rank = str(body.get("team_rank", "未获奖")).strip()
    if team_rank not in {"冠军", "亚军", "季军", "未获奖"}:
        return _error(handler, "团队赛名次无效")
    if not event_id or not group:
        return _error(handler, "请选择场次并填写组别")
    personal = body.get("personal_rankings") or []
    cleaned = []
    for i in range(5):
        item = personal[i] if i < len(personal) else {}
        name = str(item.get("name", "") if isinstance(item, dict) else item).strip()
        if name:
            reward_status = str(item.get("reward_status", "待联系") if isinstance(item, dict) else "待联系")
            if reward_status not in {"待联系", "已联系", "已兑现"}:
                reward_status = "待联系"
            score = str(item.get("score", "") if isinstance(item, dict) else "").strip()[:10]
            cleaned.append({
                "rank": i + 1, "name": name, "score": score,
                "student_id": (item.get("student_id", "") if isinstance(item, dict) else ""),
                "reward": "FDE 认证免费考试券", "reward_status": reward_status,
            })
    if any(x.get("score") for x in cleaned):
        def _score_val(row):
            try:
                return float(row.get("score") or 0)
            except ValueError:
                return 0.0
        cleaned.sort(key=_score_val, reverse=True)
        for i, row in enumerate(cleaned):
            row["rank"] = i + 1
    outcome = {"event_id": event_id, "group": group, "team_rank": team_rank,
               "personal_rankings": cleaned, "no_personal_rank": not bool(cleaned), "updated_at": _now()}
    state = _load_state()
    key = f"{event_id}|{group}"
    before = state["outcomes"].get(key)
    # 表单只提交名次与个人榜，合并保留最高分/备注等已归档字段，避免整条覆盖
    state["outcomes"][key] = {**(before or {}), **outcome}
    _audit(state, user, "更新培训成果", key, before, outcome, str(body.get("reason", "")))
    _save_state(state)
    _json(handler, {"ok": True, "outcome": outcome})


SCORE_STATUSES = {"待问卷评分确认", "已产生", "已颁奖", "未产生", "待补充"}
TEAM_RANKS = {"", "冠军", "亚军", "季军", "未进前三"}
BEST_TA_REWARDS = ["5,000 积分", "最佳助教证书", "共创群表彰"]


def _score_text(value, limit=40):
    return str(value if value is not None else "").strip()[:limit]


def handle_post_scores(handler, path):
    """记录全场个人最高分、团队最高分，并据团队最高分联动单场最佳助教。"""
    user = _require_manager(handler)
    if not user:
        return
    body = _read_json_body(handler)
    event_id = _score_text(body.get("event_id"), 64)
    if not event_id:
        return _error(handler, "请选择场次")
    status = _score_text((body.get("best_ta") or {}).get("status"), 20) or "待问卷评分确认"
    if status not in SCORE_STATUSES:
        return _error(handler, "最佳助教状态无效")
    state = _load_state()
    event = next((e for e in state.get("events", []) if e.get("id") == event_id), None)
    if not event:
        return _error(handler, "场次不存在")
    personal = body.get("personal") or {}
    team = body.get("team") or {}
    best = body.get("best_ta") or {}
    team_group = _score_text(team.get("group"))
    team_note = _score_text(team.get("note"), 120)
    # 团队作品评分出冠亚季军：只有冠军组的助教产生单场最佳助教；
    # 亚军、季军只记录名次，最佳助教记「待补充」；未进前三记「未产生」。
    rank = _score_text(team.get("rank"), 10)
    if rank not in TEAM_RANKS:
        rank = ""
    if not rank:
        qualified = bool(team.get("qualified")) if team.get("qualified") is not None else False
        rank = "冠军" if qualified else "未进前三"
    qualified = rank == "冠军"
    if rank == "未进前三":
        # 仅公布前三、本组未上榜时，冠军组属于未知信息，不沿用旧值，页面上按「待记录」展示
        team_group = ""
    before = event.get("scores")
    if qualified:
        best_ta = {
            "group": team_group,
            "name": _score_text(best.get("name")),
            "status": status if status != "未产生" else "已产生",
            "points": 10,
            "rewards": BEST_TA_REWARDS,
            "basis": "团队作品评分冠军（第 1 名），该组助教即本场最佳助教；最终名单结合会后统一反馈问卷评分",
        }
    elif rank in ("亚军", "季军"):
        best_ta = {
            "group": "",
            "name": "",
            "status": "待补充",
            "points": 0,
            "rewards": [],
            "basis": "本场团队%s（第 %d 名），仅记录名次；最佳助教待补充" % (rank, 2 if rank == "亚军" else 3),
        }
    else:
        best_ta = {
            "group": "",
            "name": "",
            "status": "未产生",
            "points": 0,
            "rewards": [],
            "basis": "团队未进入本场前三，本场不产生最佳助教",
        }
    event["scores"] = {
        "personal": {
            "name": _score_text(personal.get("name")),
            "score": _score_text(personal.get("score"), 20),
            "group": _score_text(personal.get("group")),
        },
        "team": {
            "group": team_group,
            "score": "" if not qualified else _score_text(team.get("score"), 20),
            "rank_label": "" if not qualified else _score_text(team.get("rank_label"), 20),
            "rank": rank,
            "qualified": qualified,
            "note": team_note or ("" if qualified else ("本场" + rank if rank in ("亚军", "季军") else "本场仅公布团队前三，未进入前三")),
        },
        "best_ta": best_ta,
        "updated_at": _now(),
        "updated_by": user.get("username", ""),
    }
    _audit(state, user, "更新个人/团队最高分与单场最佳助教", event_id, before, event["scores"],
           _score_text(body.get("reason"), 200))
    _save_state(state)
    _json(handler, {"ok": True, "scores": event["scores"]})


POINT_STATUSES = {"已计分", "待确认", "已作废"}


# 项目组公布的助教贡献分口径（首次加载时自动入库，可在页面里删改）
POINT_DEFAULT_RULES = [
    {"id": "RUL-DUTY-TOPIC", "name": "值班主持群话题", "points": 5, "kind": "period",
     "criteria": "值班当天在群里分享 1 个企业 AI 落地话题或案例，带动讨论，当天至少 5 条学员回复",
     "note": "每周必做 · 每人每周至少值班 1 天 · 计入讲师面试资格 / 共创专家评选"},
    {"id": "RUL-DUTY-FOLLOW", "name": "跟进负责学员", "points": 5, "kind": "period",
     "criteria": "联系学员确认进展、卡点与下一步；解决不了的转交讲师或运营；每周提交跟进表单",
     "note": "每周必做 · 与话题分合并为值班 10 分"},
    {"id": "RUL-OFFLINE-OK", "name": "线下服务达标", "points": 20, "kind": "event",
     "criteria": "每次线下服务：案例取自企业真实业务、方案可行、流程跑通、价值清晰；至少 1 名组员上台分享；1 个工作日内交原始 ZIP + 六项案例拆解",
     "note": "首次达标另有 2,000 积分 / 助教服务证书 / 腾讯定制礼物 / FDE 考试五折券"},
    {"id": "RUL-BEST-CASE", "name": "Workshop 优秀案例", "points": 10, "kind": "event",
     "criteria": "会后完善本组作品，自己试跑确认完整可运行，经项目组优秀评审通过",
     "note": "计入共创专家评选"},
    {"id": "RUL-ENT-CASE", "name": "落地企业场景案例", "points": 30, "kind": "period",
     "criteria": "确认真实需求 → 真实数据跑通 → 企业实际使用 → 提交审核（业务场景说明 / 脱敏数据样例 / Demo 演示 / 企业使用验证记录）",
     "note": "每个审核通过案例 30 分；累计 6 个获免费考试券（价值 ¥1,440）"},
]

POINT_PERIOD_RE = re.compile(r"^\d{4}-W(0[1-9]|[1-4]\d|5[0-3])$")



def _point_int(value, default=0):
    try:
        number = int(round(float(str(value).strip())))
    except (TypeError, ValueError):
        return default
    return max(-100, min(100, number))


def _points_bucket(state):
    points = state.get("ta_points")
    if not isinstance(points, dict):
        points = {}
    points.setdefault("rules", [])
    points.setdefault("entries", [])
    if not points.get("seeded"):
        have = {r.get("id") for r in points["rules"] if isinstance(r, dict)}
        for rule in POINT_DEFAULT_RULES:
            if rule.get("id") in have:
                continue
            item = dict(rule)
            item["at"] = _now()
            item["by"] = "system"
            points["rules"].append(item)
        points["seeded"] = _now()
    state["ta_points"] = points
    return points


def _new_point_id(prefix):
    return prefix + hashlib.sha1(f"{time.time_ns()}-{prefix}".encode()).hexdigest()[:10].upper()


def handle_post_points(handler, path):
    """助教计分台账：哪些行为能得分，逐条记多少分。"""
    user = _require_manager(handler)
    if not user:
        return
    body = _read_json_body(handler)
    op = _score_text(body.get("op"), 20)
    state = _load_state()
    points = _points_bucket(state)
    before = json.loads(json.dumps(points, ensure_ascii=False))
    if op == "rule_add":
        name = _score_text(body.get("name"))
        if not name:
            return _error(handler, "请填写得分行为")
        points["rules"].append({
            "id": _new_point_id("RUL-"),
            "name": name,
            "criteria": _score_text(body.get("criteria"), 200),
            "points": _point_int(body.get("points"), 0),
            "note": _score_text(body.get("note"), 200),
            "at": _now(),
            "by": user.get("username", ""),
        })
        action = "新增助教计分行为"
        target = name
    elif op == "rule_del":
        rule_id = _score_text(body.get("rule_id"), 40)
        kept = [x for x in points["rules"] if x.get("id") != rule_id]
        if len(kept) == len(points["rules"]):
            return _error(handler, "计分行为不存在")
        points["rules"] = kept
        action, target = "删除助教计分行为", rule_id
    elif op == "entry_add":
        action_name = _score_text(body.get("action"))
        if not action_name:
            return _error(handler, "请填写本次得分行为")
        status = _score_text(body.get("status"), 20) or "已计分"
        if status not in POINT_STATUSES:
            return _error(handler, "计分状态无效")
        event_id = _score_text(body.get("event_id"), 64)
        period = (_score_text(body.get("period"), 20) or "").upper()
        if period and not POINT_PERIOD_RE.match(period):
            return _error(handler, "值班周次格式应为 2026-W49 这样的形式")
        if period and event_id:
            return _error(handler, "周期项不要同时挂场次，请二选一")
        points["entries"].append({
            "id": _new_point_id("PTS-"),
            "event_id": event_id,
            "period": period,
            "topic": _score_text(body.get("topic"), 200),
            "replies": _point_int(body.get("replies"), 0),
            "rule_id": _score_text(body.get("rule_id"), 40),
            "action": action_name,
            "points": _point_int(body.get("points"), 0),
            "status": status,
            "note": _score_text(body.get("note"), 200),
            "at": _now(),
            "by": user.get("username", ""),
        })
        action, target = "登记助教计分", action_name
    elif op == "entry_del":
        entry_id = _score_text(body.get("entry_id"), 40)
        kept = [x for x in points["entries"] if x.get("id") != entry_id]
        if len(kept) == len(points["entries"]):
            return _error(handler, "计分记录不存在")
        points["entries"] = kept
        action, target = "删除助教计分记录", entry_id
    else:
        return _error(handler, "未知操作")
    points["updated_at"] = _now()
    points["updated_by"] = user.get("username", "")
    _audit(state, user, action, target, before, points,
           _score_text(body.get("reason"), 200))
    _save_state(state)
    _json(handler, {"ok": True, "ta_points": points})


CERT_CASES = {"已制作未领取", "需重新制作"}
CERT_STATUSES = {"待补寄", "待制作", "已寄出", "已领取", "已作废"}


def handle_post_cert_mail(handler, path):
    """结业证书补寄台账：按场次收纳补寄码、证书材料与人名清单。"""
    user = _require_manager(handler)
    if not user:
        return
    body = _read_json_body(handler)
    op = _score_text(body.get("op"), 20)
    event_id = _score_text(body.get("event_id"), 64)
    state = _load_state()
    book = state.get("cert_mail")
    if not isinstance(book, dict):
        book = {}
    record = book.get(event_id)
    if not isinstance(record, dict):
        event = next((e for e in state.get("events", []) if e.get("id") == event_id), None)
        if not event:
            return _error(handler, "场次不存在")
        record = {
            "batch": _score_text(body.get("batch"), 60) or event.get("title", ""),
            "qr_resource_id": "",
            "qr_note": "",
            "materials": [],
            "items": [],
        }
    record.setdefault("items", [])
    record.setdefault("materials", [])
    before = json.loads(json.dumps(record, ensure_ascii=False))
    if op == "item_add":
        name = _score_text(body.get("name"))
        if not name:
            return _error(handler, "请填写姓名")
        case = _score_text(body.get("case"), 12) or "需重新制作"
        if case not in CERT_CASES:
            return _error(handler, "补寄情形无效")
        status = _score_text(body.get("status"), 12) or ("待制作" if case == "需重新制作" else "待补寄")
        if status not in CERT_STATUSES:
            return _error(handler, "补寄状态无效")
        record["items"].append({
            "id": _new_point_id("CERT-"),
            "name": name,
            "group": _score_text(body.get("group"), 30),
            "company": _score_text(body.get("company"), 60),
            "case": case,
            "status": status,
            "basis": _score_text(body.get("basis"), 120),
            "note": _score_text(body.get("note"), 200),
            "addressed": _score_text(body.get("addressed"), 200),
            "at": _now(),
            "by": user.get("username", ""),
        })
        action, target = "登记证书补寄人员", name
    elif op == "item_update":
        item_id = _score_text(body.get("item_id"), 40)
        item = next((x for x in record["items"] if x.get("id") == item_id), None)
        if not item:
            return _error(handler, "补寄记录不存在")
        if body.get("status"):
            status = _score_text(body.get("status"), 12)
            if status not in CERT_STATUSES:
                return _error(handler, "补寄状态无效")
            item["status"] = status
        if body.get("note") is not None:
            item["note"] = _score_text(body.get("note"), 200)
        if body.get("addressed") is not None:
            item["addressed"] = _score_text(body.get("addressed"), 200)
        item["updated_at"] = _now()
        action, target = "更新证书补寄状态", item.get("name", item_id)
    elif op == "item_del":
        item_id = _score_text(body.get("item_id"), 40)
        kept = [x for x in record["items"] if x.get("id") != item_id]
        if len(kept) == len(record["items"]):
            return _error(handler, "补寄记录不存在")
        record["items"] = kept
        action, target = "删除证书补寄记录", item_id
    elif op == "meta":
        if body.get("qr_resource_id") is not None:
            record["qr_resource_id"] = _score_text(body.get("qr_resource_id"), 40)
        if body.get("qr_note") is not None:
            record["qr_note"] = _score_text(body.get("qr_note"), 120)
        if body.get("batch") is not None:
            record["batch"] = _score_text(body.get("batch"), 60)
        action, target = "更新证书补寄说明", event_id
    else:
        return _error(handler, "未知操作")
    record["updated_at"] = _now()
    record["updated_by"] = user.get("username", "")
    book[event_id] = record
    state["cert_mail"] = book
    _audit(state, user, action, target, before, record, _score_text(body.get("reason"), 200))
    _save_state(state)
    _json(handler, {"ok": True, "cert_mail": record})


def handle_post_change_password(handler, path):
    user = _require_org_user(handler)
    if not user:
        return
    body = _read_json_body(handler)
    password = str(body.get("password", ""))
    if len(password) < 8:
        return _error(handler, "新密码长度至少 8 位")
    if _ORG is None:
        return _error(handler, "认证模块未加载", 500)
    db = _ORG._db()
    ph, salt = _ORG.OA.hash_password(password)
    old_password = db.one(
        "SELECT salt,password_hash FROM users WHERE username=?", (user["username"],)
    )
    db.ex("UPDATE users SET salt=?,password_hash=? WHERE username=?", (salt, ph, user["username"]))
    state = _load_state()
    state["force_password_change"] = [x for x in state["force_password_change"] if x != user["username"]]
    _audit(state, user, "完成首次密码修改", user["username"], "default", "changed", "")
    try:
        _save_state(state)
    except Exception:
        # 密码与“首次改密”标志必须一起成功。状态文件不可写时恢复旧密码，
        # 避免页面报错后用户连原密码也无法再登录。
        if old_password:
            db.ex(
                "UPDATE users SET salt=?,password_hash=? WHERE username=?",
                (old_password["salt"], old_password["password_hash"], user["username"]),
            )
        raise
    _json(handler, {"ok": True, "msg": "密码已更新"})


DROP_SENDER_ROLES = ("", OFFICIAL_ROLE, SITE_ROLE, ASSISTANT_ROLE)


def handle_post_resource(handler, path):
    user = _require_org_user(handler)
    if not user:
        return
    state_peek = _load_state()
    if not _has_classroom_access(user, state_peek):
        return _error(handler, "当前账号未获 FDE 课堂工作台授权", 403)
    manager = _is_manager(user, state_peek)
    assignment_peek = state_peek.get("assignments", {}).get(user.get("username"), {})
    role_peek = _role_of(assignment_peek)
    if not manager and role_peek not in DROP_SENDER_ROLES:
        return _error(handler, "只有助教/官方/场地老师可以下发文件", 403)
    fields, files, err = _parse_multipart(handler)
    if err:
        return _error(handler, err)
    fobj = next(iter(files.get("file") or ()), None)
    if fobj is None:
        return _error(handler, "请选择要下发的文件")
    raw = fobj.file.read()
    if len(raw) > MAX_UPLOAD_BYTES:
        return _error(handler, "文件超过大小限制")
    rid = "RES-" + hashlib.sha1(f"{time.time_ns()}|{fobj.filename}".encode()).hexdigest()[:10].upper()
    ext = Path(fobj.filename or "file").suffix.lower()
    resource_dir = CLASSROOM_DIR / "resources"
    resource_dir.mkdir(parents=True, exist_ok=True)
    saved = resource_dir / f"{rid}{ext}"
    saved.write_bytes(raw)
    visibility = fields.get("visibility", "all")
    if visibility not in {"all", "group", "users"}:
        visibility = "all"
    if not manager and visibility == "group":
        own_grp = str(assignment_peek.get("group") or "").strip()
        if not own_grp:
            return _error(handler, "你还没有分配组别，无法只发给本组", 403)
    item = {
        "id": rid, "title": fields.get("title") or fobj.filename,
        "original_name": fobj.filename, "saved_as": saved.name,
        "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
        "visibility": visibility, "target": fields.get("target", "").strip(),
        "event_id": fields.get("event_id", "").strip(),
        "group": (fields.get("group", "").strip() or (fields.get("target", "").strip() if visibility == "group" else "")),
        "category": fields.get("category", "classroom").strip() or "classroom",
        "issued_by": user.get("username"), "issued_by_name": user.get("display_name"), "issued_at": _now(),
        "issued_role": "管理员" if manager else role_peek,
        "note": _score_text(fields.get("note"), 200),
    }
    state = _load_state()
    state["resources"].append(item)
    _audit(state, user, "下发课堂文件", rid, None, item, fields.get("reason", ""))
    _save_state(state)
    _json(handler, {"ok": True, "resource": item})


def _drop_target_label(item, state):
    vis, target = item.get("visibility", "all"), str(item.get("target", "") or "")
    if vis == "all":
        return "全场学员"
    if vis == "users":
        names = []
        for u in [x.strip() for x in target.split(",") if x.strip()]:
            a = state.get("assignments", {}).get(u, {})
            names.append(a.get("display_name") or u)
        return "指定学员：" + ("、".join(names) if names else target)
    if vis == "group":
        return "本组：" + target
    if vis == "event":
        return "本场次"
    return vis


def handle_get_drops(handler, path):
    """收发通道清单：我收到的 / 我发出的（教师机式收发）。"""
    user = _require_org_user(handler)
    if not user:
        return
    state = _load_state()
    if not _has_classroom_access(user, state):
        return _error(handler, "当前账号未获 FDE 课堂工作台授权", 403)
    me = str(user.get("username", ""))
    manager = _is_manager(user, state)
    items = [x for x in state.get("resources", []) if x.get("category") in ("drop", "classroom", "group_share")]
    received, sent = [], []
    for x in items:
        row = {
            "id": x.get("id"), "title": x.get("title") or x.get("original_name"),
            "original_name": x.get("original_name"), "size": x.get("size"),
            "at": x.get("issued_at"), "by": x.get("issued_by_name") or x.get("issued_by"),
            "by_role": x.get("issued_role") or "", "note": x.get("note") or "",
            "target": _drop_target_label(x, state), "visibility": x.get("visibility"),
            "ip": x.get("ip") or "", "by_account": x.get("issued_by") or "",
            "channel": x.get("source_channel") or ("收发通道" if x.get("issued_by") != "relay" else "上传码"),
        }
        if str(x.get("issued_by")) == me:
            sent.append(row)
            continue
        if _resource_visible(user, x, state):
            received.append(row)
    sent.sort(key=lambda r: str(r.get("at") or ""), reverse=True)
    received.sort(key=lambda r: str(r.get("at") or ""), reverse=True)
    _json(handler, {"ok": True, "manager": manager,
                    "sent": (sent if manager else sent)[:80], "received": received[:80],
                    "can_send": bool(manager or _role_of(state.get("assignments", {}).get(me, {})) in DROP_SENDER_ROLES),
                    "my_group": state.get("assignments", {}).get(me, {}).get("group", "")})


RELAY_ALPHABET = "ACDEFGHJKLMNPQRTUVWXY34679"
RELAY_DIR = CLASSROOM_DIR / "relay"
RELAY_MAX_HOURS = 24 * 14


def _relay_code():
    return "".join(random.choice(RELAY_ALPHABET) for _ in range(6))


def _relay_find(state, code):
    for item in state.get("relay", []):
        if item.get("code") == code:
            return item
    return None


def _relay_expired(item):
    try:
        exp = datetime.fromisoformat(str(item.get("expires_at", "")).replace("Z", "+00:00"))
    except Exception:
        return False
    return exp < datetime.now(timezone.utc)


def _relay_public(item, state):
    body = {"code": item.get("code"), "kind": item.get("kind"), "note": item.get("note", ""),
            "expires_at": item.get("expires_at", ""), "expired": _relay_expired(item),
            "creator": item.get("creator_name", ""), "uploads": []}
    if item.get("kind") == "out":
        res = next((x for x in state.get("resources", []) if x.get("id") == item.get("resource_id")), None)
        if res:
            body["file"] = {"name": res.get("original_name") or res.get("title"),
                            "size": res.get("size"), "at": res.get("issued_at")}
    else:
        body["uploads"] = [{"name": u.get("name"), "size": u.get("size"), "at": u.get("at"),
                            "by": u.get("by", ""), "ip": u.get("ip", "")} for u in (item.get("uploads") or [])]
    return body


def handle_post_relay_create(handler, path):
    """助教/官方/场地生成中转码：out=让对方下载已发文件，in=让对方免登录投递。"""
    user = _require_org_user(handler)
    if not user:
        return
    state = _load_state()
    if not _has_classroom_access(user, state):
        return _error(handler, "当前账号未获 FDE 课堂工作台授权", 403)
    manager = _is_manager(user, state)
    role = _role_of(state.get("assignments", {}).get(user.get("username"), {}))
    if not manager and role not in DROP_SENDER_ROLES:
        return _error(handler, "只有助教/官方/场地老师可以生成中转码", 403)
    body = _read_json_body(handler) or {}
    kind = str(body.get("kind") or "out").strip().lower()
    if kind not in ("in", "out"):
        return _error(handler, "kind 只能是 in 或 out")
    resource_id = str(body.get("resource_id") or "").strip()
    if kind == "out":
        res = next((x for x in state.get("resources", []) if x.get("id") == resource_id), None)
        if not res:
            return _error(handler, "要分享的文件不存在")
        if str(res.get("issued_by")) != str(user.get("username")) and not manager:
            return _error(handler, "只能分享自己发出的文件", 403)
    try:
        hours = int(body.get("ttl_hours") or 72)
    except Exception:
        hours = 72
    hours = max(1, min(RELAY_MAX_HOURS, hours))
    code = _relay_code()
    while _relay_find(state, code):
        code = _relay_code()
    item = {
        "code": code, "kind": kind, "resource_id": resource_id,
        "note": _score_text(body.get("note"), 120),
        "creator": user.get("username"), "creator_name": user.get("display_name"),
        "created_at": _now(),
        "expires_at": (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat(timespec="seconds"),
        "uploads": [],
    }
    state.setdefault("relay", []).append(item)
    _audit(state, user, "生成中转码", code, None, {"kind": kind, "resource_id": resource_id}, item["note"])
    _save_state(state)
    _json(handler, {"ok": True, "relay": _relay_public(item, state),
                    "url": "/account/relay.html?c=" + code})


def handle_get_relay_info(handler, path):
    code = re.sub(r"[^A-Z0-9]", "", str(path).split("/relay/")[-1].split("/")[0].upper())[:6]
    state = _load_state()
    item = _relay_find(state, code)
    if not item:
        return _json(handler, {"ok": False, "msg": "取件码不存在或已失效"}, 404)
    _json(handler, _relay_public(item, state))


def handle_get_relay_file(handler, path):
    code = re.sub(r"[^A-Z0-9]", "", str(path).split("/relay/")[-1].split("/")[0].upper())[:6]
    state = _load_state()
    item = _relay_find(state, code)
    if not item or item.get("kind") != "out":
        return _error(handler, "取件码不存在或不是下载码", 404)
    if _relay_expired(item):
        return _error(handler, "取件码已过期，请让助教重新生成", 410)
    res = next((x for x in state.get("resources", []) if x.get("id") == item.get("resource_id")), None)
    if not res:
        return _error(handler, "文件已被移除", 404)
    _send_any_file(handler, CLASSROOM_DIR / "resources" / res.get("saved_as", ""),
                   res.get("original_name") or res.get("title") or "file")


def handle_post_relay_upload(handler, path):
    """免登录投递：任何拿到上传码的人都能交文件，落到助教的接收清单里。"""
    code = re.sub(r"[^A-Z0-9]", "", str(path).split("/relay/")[-1].split("/")[0].upper())[:6]
    state = _load_state()
    item = _relay_find(state, code)
    if not item or item.get("kind") != "in":
        return _error(handler, "上传码不存在或不是投递码", 404)
    if _relay_expired(item):
        return _error(handler, "上传码已过期，请让助教重新生成", 410)
    fields, files, err = _parse_multipart(handler)
    if err:
        return _error(handler, err)
    fobj = next(iter(files.get("file") or ()), None)
    if fobj is None:
        return _error(handler, "请选择要提交的文件")
    raw = fobj.file.read()
    if len(raw) > MAX_UPLOAD_BYTES:
        return _error(handler, "文件超过大小限制")
    RELAY_DIR.mkdir(parents=True, exist_ok=True)
    rid = "RES-" + hashlib.sha1(f"{time.time_ns()}|{fobj.filename}|{code}".encode()).hexdigest()[:10].upper()
    ext = Path(fobj.filename or "file").suffix.lower()
    ext = ext if re.fullmatch(r"\.[a-z0-9]{1,8}", ext or "") else ""
    saved = CLASSROOM_DIR / "resources" / (rid + ext)
    saved.parent.mkdir(parents=True, exist_ok=True)
    saved.write_bytes(raw)
    who = _score_text(fields.get("name"), 40) or "未署名"
    res = {
        "id": rid, "title": fobj.filename, "original_name": fobj.filename, "saved_as": saved.name,
        "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
        "visibility": "users", "target": str(item.get("creator", "")),
        "event_id": str(item.get("event_id", "") or "") or _latest_event_id(state), "group": "",
        "category": "drop", "note": who + ("｜" + _score_text(fields.get("note"), 120) if fields.get("note") else ""),
        "issued_by": "relay:" + code, "issued_by_name": who + "（免登录投递）",
        "issued_role": "外来投递", "issued_at": _now(),
        "ip": _client_ip(handler), "source_channel": "上传码 " + code,
    }
    state.setdefault("resources", []).append(res)
    item.setdefault("uploads", []).append({"name": fobj.filename, "size": len(raw), "at": _now(),
                                           "by": who, "rid": rid, "ip": _client_ip(handler)})
    state.setdefault("audit", []).append({"at": _now(), "actor": who, "action": "免登录投递",
                                          "target": code, "detail": {"file": fobj.filename, "size": len(raw)}})
    _save_state(state)
    _json(handler, {"ok": True, "msg": "已提交，助教可在接收清单里下载", "file": fobj.filename})


def _latest_event_id(state):
    """免登录投递没带场次时的兜底：落到最近一个已排期的场次，避免收集站里全是「未关联场次」。"""
    evs = [e for e in (state.get("events") or []) if e.get("id")]
    if not evs:
        return ""
    evs.sort(key=lambda e: str(e.get("date") or ""))
    return str(evs[-1].get("id") or "")


def _class_drop(state):
    """取（必要时创建）班级固定投递码：长期有效，供网页端与小仁同学拖拽投递。"""
    settings = state.setdefault("settings", {})
    code = str(settings.get("drop_code") or "").strip().upper()
    item = _relay_find(state, code) if code else None
    if item and item.get("kind") == "in":
        return item
    code = _relay_code()
    while _relay_find(state, code):
        code = _relay_code()
    item = {
        "code": code, "kind": "in", "resource_id": "",
        "note": "教师机·班级投递（网页/小仁同学拖拽）",
        "creator": "system", "creator_name": "FDE 教师机",
        "created_at": _now(),
        "expires_at": (datetime.now(timezone.utc) + timedelta(days=3650)).isoformat(timespec="seconds"),
        "uploads": [],
    }
    state.setdefault("relay", []).append(item)
    settings["drop_code"] = code
    return item


def handle_get_relay_class(handler, path):
    """返回班级固定投递码，供网页拖拽区与小仁同学客户端直接使用。"""
    state = _load_state()
    item = _class_drop(state)
    _save_state(state)
    _json(handler, {"ok": True, "code": item["code"], "url": "/account/relay.html?c=" + item["code"],
                    "kind": "in", "note": item.get("note", "")})


def handle_get_resource(handler, path):
    user = _require_org_user(handler)
    if not user:
        return
    rid = (up.parse_qs(up.urlparse(path).query).get("id") or [""])[0]
    state = _load_state()
    item = next((x for x in state.get("resources", []) if x.get("id") == rid), None)
    if not item or not _resource_visible(user, item, state):
        return _error(handler, "文件不存在或无权访问", 404)
    inline = (up.parse_qs(up.urlparse(path).query).get("inline") or ["0"])[0].lower() in {"1", "true", "yes"}
    path_obj = CLASSROOM_DIR / "resources" / item.get("saved_as", "")
    _send_any_file(handler, path_obj, item.get("original_name") or item.get("title") or "resource", inline=inline)


def handle_post_travel_update(handler, path):
    user = _require_manager(handler)
    if not user:
        return
    body = _read_json_body(handler)
    travel_id = str(body.get("travel_id", "")).strip()
    state = _load_state()
    item = next((x for x in state.get("travel", []) if x.get("id") == travel_id), None)
    if not item:
        return _error(handler, "行程不存在", 404)
    before = json.loads(json.dumps(item, ensure_ascii=False))
    for key in ("type", "title", "date", "departure_time", "arrival_time", "flight_no", "train_no",
                "gate", "platform", "from", "to", "hotel", "duration", "price", "currency", "notes",
                "order_no", "ticket_no", "seat", "carriage", "cabin", "fare_original", "discount",
                "toll", "payment_time", "trip_id", "route_full", "activity_context",
                "activity_note", "toll_note", "event_id", "non_fde"):
        if key in body:
            item[key] = body[key]
    if item.get("date") and item.get("departure_time"):
        item["depart_at"] = f"{item['date']}T{item['departure_time']}:00+08:00"
        old_done = {r.get("text"): r.get("done", False) for r in item.get("reminders", [])}
        item["reminders"] = _travel_reminders(item)
        for reminder in item["reminders"]:
            reminder["done"] = old_done.get(reminder["text"], False)
    item["updated_at"] = _now()
    _audit(state, user, "更新出行行程", travel_id, before, item, str(body.get("reason", "")))
    _save_state(state)
    _json(handler, {"ok": True, "travel": item})


def handle_post_transit_add(handler, path):
    """新增一条城内通勤支出（打车/地铁/轻轨/公交等），类目按场次城市预置。"""
    user = _require_manager(handler)
    if not user:
        return
    body = _read_json_body(handler)
    event_id = str(body.get("event_id", "")).strip()
    cat = str(body.get("cat", "")).strip()
    cat = TRANSIT_LEGACY_TYPE.get(cat, cat)
    if cat not in TRANSIT_CAT_LABEL:
        return _error(handler, "未知的城内通勤类目", 400)
    try:
        amount = round(float(body.get("amount") or 0), 2)
    except Exception:
        return _error(handler, "金额格式不正确", 400)
    if amount <= 0:
        return _error(handler, "金额需大于 0", 400)
    state = _load_state()
    event = next((e for e in state.get("events", []) if e.get("id") == event_id), None)
    if not event:
        return _error(handler, "场次不存在", 404)
    city = _event_city(event.get("city", ""), event.get("address", ""), event.get("title", "")) or event.get("city", "")
    label = next((c["label"] for c in _transit_cats_for(city) if c["key"] == cat), TRANSIT_CAT_LABEL[cat])
    item = {
        "id": "TRV-" + hashlib.sha1(f"{time.time_ns()}|{event_id}|{cat}".encode()).hexdigest()[:10].upper(),
        "type": cat, "cat_label": label, "city": city, "event_id": event_id,
        "title": f"城内通勤 · {label}",
        "date": str(body.get("date", "")).strip() or event.get("date", ""),
        "departure_time": "", "arrival_time": "",
        "price": amount, "currency": "CNY",
        "notes": str(body.get("note", "")).strip(),
        "created_at": _now(), "created_by": user.get("username"), "source": "manual",
    }
    state.setdefault("travel", []).append(item)
    _audit(state, user, "新增城内通勤支出", item["id"], None, item, item["notes"] or item["title"])
    _save_state(state)
    _json(handler, {"ok": True, "travel": item})


QUIZ_BANK_FILES = ("quiz_cid.json", "quiz_cwb.json")


def _quiz_bank():
    """读取助教自测题库（官方考纲镜像 + 模拟题），文件缺失时跳过。"""
    exams = []
    for name in QUIZ_BANK_FILES:
        path = MODULE_DIR / "static" / name
        if not path.is_file():
            continue
        try:
            exams.append(json.loads(path.read_text(encoding="utf-8")))
        except Exception:
            continue
    return {"ok": True, "exams": exams, "updated": _now()}


def handle_get_quiz(handler, path):
    user = _require_org_user(handler)
    if not user:
        return
    state = _load_state()
    if not _has_classroom_access(user, state):
        return _error(handler, "当前账号未获 FDE 课堂工作台授权", 403)
    _json(handler, _quiz_bank())


def handle_post_quiz_attempt(handler, path):
    """记录一次自测成绩（每次随机抽题，成绩只做个人练习轨迹）。"""
    user = _require_org_user(handler)
    if not user:
        return
    state = _load_state()
    if not _has_classroom_access(user, state):
        return _error(handler, "当前账号未获 FDE 课堂工作台授权", 403)
    body = _read_json_body(handler)
    exam = str(body.get("exam", "")).strip().upper()
    if exam not in {"CID", "CWB"}:
        return _error(handler, "未知的考试科目", 400)
    try:
        score = round(float(body.get("score") or 0), 1)
        total = round(float(body.get("total") or 100), 1)
        used = int(body.get("used_sec") or 0)
    except Exception:
        return _error(handler, "成绩格式不正确", 400)
    item = {
        "id": "QZ-" + hashlib.sha1(f"{time.time_ns()}|{user.get('username')}|{exam}".encode()).hexdigest()[:10].upper(),
        "at": _now(), "username": user.get("username"), "exam": exam,
        "score": score, "total": total, "passed": score >= 70,
        "right": int(body.get("right") or 0), "wrong": int(body.get("wrong") or 0),
        "blank": int(body.get("blank") or 0), "used_sec": used,
        "chapters": body.get("chapters") or {},
    }
    state.setdefault("quiz_attempts", []).append(item)
    state["quiz_attempts"] = state["quiz_attempts"][-2000:]
    _save_state(state)
    _json(handler, {"ok": True, "attempt": item})


def handle_get_travel_document(handler, path):
    user = _require_manager(handler)
    if not user:
        return
    doc_id = (up.parse_qs(up.urlparse(path).query).get("id") or [""])[0]
    state = _load_state()
    item = next((x for x in state.get("travel", []) if (x.get("document") or {}).get("id") == doc_id), None)
    if not item:
        return _error(handler, "行程单证不存在", 404)
    doc = item.get("document") or {}
    _send_any_file(handler, CLASSROOM_DIR / "travel_docs" / doc.get("saved_as", ""),
                   doc.get("original_name") or "travel-document")


def handle_post_reminder_done(handler, path):
    user = _require_org_user(handler)
    if not user:
        return
    body = _read_json_body(handler)
    travel_id = str(body.get("travel_id", "")).strip()
    reminder_at = str(body.get("at", "")).strip()
    state = _load_state()
    item = next((x for x in state.get("travel", []) if x.get("id") == travel_id), None)
    if not item or (not _is_manager(user, state) and item.get("created_by") != user.get("username")):
        return _error(handler, "行程不存在或无权限", 404)
    reminder = next((r for r in item.get("reminders", []) if r.get("at") == reminder_at), None)
    if not reminder:
        return _error(handler, "提醒不存在", 404)
    before = dict(reminder)
    reminder["done"] = bool(body.get("done", True))
    _audit(state, user, "更新行程提醒", travel_id, before, reminder, "")
    _save_state(state)
    _json(handler, {"ok": True, "reminder": reminder})


# ---------------------------------------------------------------------------
# 分发入口
# ---------------------------------------------------------------------------

# ── 城内通勤费用类目（按城市预置；前端按实际数据自动成列）──
TRANSIT_CATS = [
    ("taxi", "打车/网约车"),
    ("metro", "地铁"),
    ("rail", "轻轨/城际"),
    ("maglev", "磁浮快线"),
    ("airport_bus", "机场巴士"),
    ("bus", "公交"),
    ("bike", "共享单车/电单车"),
    ("parking", "停车费/过路费"),
    ("local_other", "市内其他"),
]
TRANSIT_CAT_LABEL = dict(TRANSIT_CATS)
TRANSIT_CITY_CATS = {
    "长沙": ["taxi", "metro", "maglev", "bus", "bike", "parking", "local_other"],
    "合肥": ["taxi", "metro", "airport_bus", "bus", "bike", "parking", "local_other"],
}
TRANSIT_CITY_LABEL = {
    "长沙": {"maglev": "磁浮快线（南站↔机场）"},
    "合肥": {"airport_bus": "机场巴士/空铁快线"},
}
TRANSIT_LEGACY_TYPE = {"car": "taxi"}


def _transit_cats_for(city: str) -> list:
    city = (city or "").strip()
    keys = TRANSIT_CITY_CATS.get(city) or [k for k, _ in TRANSIT_CATS]
    labels = TRANSIT_CITY_LABEL.get(city, {})
    return [{"key": k, "label": labels.get(k) or TRANSIT_CAT_LABEL.get(k, k)} for k in keys]


JOIN_PASSWORD_MIN = 8


def _join_username_base(wechat):
    base = re.sub(r"[^a-z0-9_]", "", str(wechat or "").lower())
    return base or "site"


def handle_get_join_options(handler, path):
    """报名页用的公开场次清单：只有日期/时间/场地，不含任何学员数据。"""
    state = _load_state()
    rows = []
    for e in state.get("events", []):
        if not e.get("id"):
            continue
        label = " ".join(str(e.get(k, "") or "").strip() for k in ("date", "time", "title")).strip()
        rows.append({"id": e.get("id"), "label": label or e.get("id")})
    _json(handler, {"ok": True, "events": rows})


def handle_post_join(handler, path):
    """场地工作人员扫码自助开通（填表即开通）：账号=微信号，只能看所选场次。"""
    if _ORG is None:
        return _error(handler, "认证模块未加载", 500)
    body = _read_json_body(handler)
    name = str(body.get("name", "")).strip()
    wechat = str(body.get("wechat", "")).strip()
    phone = str(body.get("phone", "")).strip()
    eid = str(body.get("event_id", "")).strip()
    password = str(body.get("password", ""))
    if len(name) < 2:
        return _error(handler, "请填写真实姓名")
    if len(wechat) < 4:
        return _error(handler, "请填写微信号（至少 4 位）")
    if phone and not re.match(r"^1\d{10}$", phone):
        return _error(handler, "手机号格式不对")
    if len(password) < JOIN_PASSWORD_MIN:
        return _error(handler, "密码至少 %d 位" % JOIN_PASSWORD_MIN)
    state = _load_state()
    event = next((e for e in state.get("events", []) if e.get("id") == eid), None)
    if not event:
        return _error(handler, "请选择要参与的场次")
    db = _ORG._db()
    org_id = _ORG._org_id(db)
    if not org_id:
        return _error(handler, "组织不存在", 500)
    base = _join_username_base(wechat)
    same = db.one("SELECT display_name FROM users WHERE username=?", (base,))
    if same and (same["display_name"] or "").strip() == name:
        # 同微信号同名已存在：不自动登录、不覆盖，避免有人冒用他人微信号
        return _error(handler, "这个微信号已经注册过，请直接到账号中心用微信号登录；忘记密码请联系管理员重置", 409)
    username, existed = _unique_username(db, base, name)
    created = _ORG.OA.admin_create_user(
        db, org_id, username=username, password=password, display_name=name,
        phone=phone, email="", company="", job_title="场地工作人员",
        role_code="fde_student", operator="self_join",
    )
    if not created.get("ok"):
        return _error(handler, created.get("msg") or "账号创建失败", 400)
    before = state["assignments"].get(username)
    after = {"display_name": name, "classroom_role": SITE_ROLE, "collaboration_role": "",
             "group": "", "event_id": eid, "wechat": wechat, "phone": phone}
    state["assignments"][username] = after
    if username in state.get("force_password_change", []):
        state["force_password_change"] = [u for u in state["force_password_change"] if u != username]
    _audit(state, {"username": username, "display_name": name}, "场地自助开通", username, before, after,
           "扫码注册：" + str(event.get("date", "")) + " " + str(event.get("title", "")))
    _save_state(state)
    token = _ORG.OA.issue_session(db, username).get("token", "")
    if not token:
        return _error(handler, "账号已创建，但自动登录失败，请到账号中心用微信号登录", 500)
    _ORG._set_cookie(handler, token, payload={
        "ok": True, "username": username, "role": SITE_ROLE,
        "display_name": name, "event": {"id": eid, "label": str(event.get("date", "")) + " " + str(event.get("title", "")).strip()},
        "next": "/fde-submit/ta/",
    })


FDE_ROUTES = [
    ("POST", r"^/api/fde-submit$", handle_post_upload),
    ("GET", r"^/api/fde-submit/status$", handle_get_status),
    ("GET", r"^/api/fde-submit/download$", handle_get_download),
    ("GET", r"^/api/fde-submit/classroom$", handle_get_classroom),
    ("GET", r"^/api/fde-submit/classroom/master$", handle_get_master_table),
    ("GET", r"^/api/fde-submit/classroom/qr$", handle_get_qr),
    ("GET", r"^/api/fde-submit/classroom/join-options$", handle_get_join_options),
    ("POST", r"^/api/fde-submit/classroom/join$", handle_post_join),
    ("POST", r"^/api/fde-submit/classroom/settings$", handle_post_settings),
    ("POST", r"^/api/fde-submit/classroom/assign$", handle_post_assign),
    ("POST", r"^/api/fde-submit/classroom/team-division$", handle_post_team_division),
    ("POST", r"^/api/fde-submit/classroom/import$", handle_post_import),
    ("POST", r"^/api/fde-submit/classroom/event-intake$", handle_post_event_intake),
    ("POST", r"^/api/fde-submit/classroom/roster-change$", handle_post_roster_change),
    ("POST", r"^/api/fde-submit/classroom/outcome$", handle_post_outcome),
    ("POST", r"^/api/fde-submit/classroom/scores$", handle_post_scores),
    ("POST", r"^/api/fde-submit/classroom/points$", handle_post_points),
    ("POST", r"^/api/fde-submit/classroom/cert-mail$", handle_post_cert_mail),
    ("POST", r"^/api/fde-submit/classroom/fde-score$", handle_post_fde_score),
    ("POST", r"^/api/fde-submit/classroom/faq$", handle_post_faq),
    ("POST", r"^/api/fde-submit/classroom/group-upload$", handle_post_group_upload),
    ("POST", r"^/api/fde-submit/classroom/case-check$", handle_post_case_check),
    ("POST", r"^/api/fde-submit/classroom/case-upload$", handle_post_case_upload),
    ("POST", r"^/api/fde-submit/classroom/change-password$", handle_post_change_password),
    ("POST", r"^/api/fde-submit/classroom/resource$", handle_post_resource),
    ("GET", r"^/api/fde-submit/classroom/drops$", handle_get_drops),
    ("POST", r"^/api/fde-submit/classroom/relay-create$", handle_post_relay_create),
    ("GET", r"^/api/fde-submit/relay/[A-Z0-9]{6}/file$", handle_get_relay_file),
    ("POST", r"^/api/fde-submit/relay/[A-Z0-9]{6}/upload$", handle_post_relay_upload),
    ("GET", r"^/api/fde-submit/relay-class$", handle_get_relay_class),
    ("GET", r"^/api/fde-submit/relay/[A-Z0-9]{6}$", handle_get_relay_info),
    ("GET", r"^/api/fde-submit/classroom/resource$", handle_get_resource),
    ("POST", r"^/api/fde-submit/classroom/travel-update$", handle_post_travel_update),
    ("POST", r"^/api/fde-submit/classroom/transit-add$", handle_post_transit_add),
    ("GET", r"^/api/fde-submit/classroom/quiz$", handle_get_quiz),
    ("POST", r"^/api/fde-submit/classroom/quiz-attempt$", handle_post_quiz_attempt),
    ("GET", r"^/api/fde-submit/classroom/travel-document$", handle_get_travel_document),
    ("POST", r"^/api/fde-submit/classroom/reminder-done$", handle_post_reminder_done),
]

if _SCAN is not None:
    FDE_ROUTES += [
        ("POST", r"^/api/fde-submit/classroom/scan-ticket$", _SCAN.handle_post_scan_ticket),
        ("GET", r"^/api/fde-submit/classroom/scan-tickets$", _SCAN.handle_get_scan_tickets),
        ("POST", r"^/api/fde-submit/classroom/scan-revoke$", _SCAN.handle_post_scan_revoke),
        ("GET", r"^/api/fde-submit/classroom/scan-info$", _SCAN.handle_get_scan_info),
        ("POST", r"^/api/fde-submit/classroom/scan-create$", _SCAN.handle_post_scan_create),
    ]

if _COL is not None:
    FDE_ROUTES += [
        ("GET", r"^/api/fde-submit/classroom/collect$", _COL.handle_get_collect),
        ("GET", r"^/api/fde-submit/classroom/collect-zip$", _COL.handle_get_collect_zip),
        ("GET", r"^/api/fde-submit/classroom/collect-file$", _COL.handle_get_collect_file),
        ("POST", r"^/api/fde-submit/classroom/case-attach$", _COL.handle_post_case_attach_event),
    ]

if _GRP is not None:
    FDE_ROUTES += [
        ("GET", r"^/api/fde-submit/classroom/groups$", _GRP.handle_get_groups),
        ("POST", r"^/api/fde-submit/classroom/group-create$", _GRP.handle_post_group_create),
        ("POST", r"^/api/fde-submit/classroom/group-answer$", _GRP.handle_post_group_answer),
        ("POST", r"^/api/fde-submit/classroom/group-assign$", _GRP.handle_post_group_assign),
        ("POST", r"^/api/fde-submit/classroom/group-delete$", _GRP.handle_post_group_delete),
        ("POST", r"^/api/fde-submit/classroom/event-class$", _GRP.handle_post_event_class),
    ]


def dispatch(handler, method, path):
    """供 app.py 调用。命中 fde 路由处理并返回 True，否则 False。"""
    clean = up.urlparse(path).path
    if not (clean == "/api/fde-submit" or clean.startswith("/api/fde-submit/")):
        return False
    for m, pattern, fn in FDE_ROUTES:
        if m != method:
            continue
        if re.match(pattern, clean):
            fn(handler, path)
            return True
    _json(handler, {"ok": False, "msg": "接口不存在"}, 404)
    return True
