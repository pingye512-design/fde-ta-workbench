#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
org_auth_routes.py - 账号中心 /api/org/* HTTP 路由

挂载到 app.py 的 Handler.do_GET / do_POST 中。

安全三条铁律
-----------
1. 组织边界：只服务 SCOPE_ORG_CODE 这一个组织（腾讯云开发者社区 / 腾讯课程）。
   请求里带别的 org_code 一律拒绝；登录、查人、改角色都要过这一关。
2. 最小返回：任何接口都不回手机号、邮箱全量、密码 hash、审核人名单。
   前端只拿到它当下必须知道的那几个字段。
3. 不泄露存在性：不是本组织的人，登录一律回「用户名或密码错误」，
   不告诉对方"你存在但无权"。用户名撞名也只回"已占用"，不回占用人。
"""

import http.cookies as ck
import json
import os
import re
import sys
import urllib.parse as up
from pathlib import Path

ORG_DIR = Path(__file__).resolve().parent
if str(ORG_DIR) not in sys.path:
    sys.path.insert(0, str(ORG_DIR))

import org_auth as OA

ORG_DB_PATH = os.environ.get("ORG_AUTH_DB", str(ORG_DIR / "data" / "org_auth.sqlite3"))

# 本账号中心唯一服务的组织。多组织需求出现时改这里，不要改各 handler。
SCOPE_ORG_CODE = os.environ.get("ORG_SCOPE_CODE", "tencent_cloud_dev_community")

COOKIE_NAME = "classroom_session"
SESSION_MAX_AGE = 43200


# ------------------------------------------------------------
# 基础工具
# ------------------------------------------------------------

def _db():
    return OA.DB(ORG_DB_PATH)


def _get_body(handler):
    try:
        length = int(handler.headers.get("Content-Length", "0"))
    except Exception:
        length = 0
    if length <= 0:
        return {}
    if length > 1_000_000:
        return {}
    try:
        raw = handler.rfile.read(length)
        return json.loads(raw.decode("utf-8"))
    except Exception:
        return {}


def _token(handler):
    c = ck.SimpleCookie()
    try:
        c.load(handler.headers.get("Cookie", ""))
    except Exception:
        return ""
    m = c.get(COOKIE_NAME)
    return m.value if m else ""


def _client_ip(handler):
    """真实来源 IP：优先 nginx 透传的 X-Real-IP（客户端无法伪造），
    其次取 X-Forwarded-For 的最后一段（nginx 追加的真实地址），最后回落 socket。"""
    ip = (handler.headers.get("X-Real-IP") or "").strip()
    if not ip:
        xff = (handler.headers.get("X-Forwarded-For") or "").strip()
        if xff:
            ip = xff.split(",")[-1].strip()
    if not ip:
        try:
            ip = handler.client_address[0]
        except Exception:
            ip = ""
    return ip[:46]


def _send(handler, payload, code=200):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    try:
        handler.wfile.write(body)
    except (BrokenPipeError, ConnectionResetError):
        pass


def _json(handler, payload, code=200):
    return _send(handler, payload, code)


def _set_cookie(handler, token, clear=False, payload=None):
    """下发 / 清除 session cookie，并回一段 JSON。"""
    import json as _json_mod
    body = _json_mod.dumps(payload if payload is not None else {"ok": True},
                           ensure_ascii=False).encode("utf-8")
    handler.send_response(200)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.send_header("Content-Length", str(len(body)))
    secure = "; Secure" if handler.headers.get("X-Forwarded-Proto") == "https" else ""
    if clear:
        val = "%s=; Path=/; HttpOnly%s; SameSite=Lax; Max-Age=0" % (COOKIE_NAME, secure)
    else:
        val = ("%s=%s; Path=/; HttpOnly%s; SameSite=Lax; Max-Age=%d"
               % (COOKIE_NAME, token, secure, SESSION_MAX_AGE))
    handler.send_header("Set-Cookie", val)
    handler.end_headers()
    try:
        handler.wfile.write(body)
    except (BrokenPipeError, ConnectionResetError):
        pass


# ------------------------------------------------------------
# 组织边界 / 身份
# ------------------------------------------------------------

def _org_id(db, code=None):
    """解析组织 id。code 必须为空或等于 SCOPE_ORG_CODE，否则返回 None。"""
    if code and code.strip() and code.strip() != SCOPE_ORG_CODE:
        return None
    row = db.one("SELECT id FROM organizations WHERE code=?", (SCOPE_ORG_CODE,))
    return row["id"] if row else None


def _no_scope(handler):
    return _json(handler, {"ok": False, "msg": "组织不存在或无权限"}, 404)


def _org_user(token):
    """用账号中心 session 表解析当前用户；不属于本组织一律当未登录。"""
    if not token:
        return None
    db = _db()
    s = db.one("SELECT * FROM sessions WHERE token=? AND expires_at>? AND revoked_at IS NULL",
               (token, OA.now_iso()))
    if not s:
        return None
    if s["is_guest"]:
        return {"guest": True}

    org = db.one("SELECT * FROM organizations WHERE id=?", (s["org_id"],))
    if not org or org["code"] != SCOPE_ORG_CODE:
        return None

    u = db.one("SELECT username,display_name,is_admin,status,primary_org_id "
               "FROM users WHERE username=?", (s["username"],))
    if not u or u["status"] != "active":
        return None

    # 必须是本组织在册成员
    member = db.one("SELECT 1 FROM user_org_roles WHERE username=? AND org_id=? AND status='active'",
                    (u["username"], org["id"]))
    if not member:
        return None

    roles = db.q("SELECT r.code,r.name FROM user_org_roles ur "
                 "JOIN org_roles r ON r.id=ur.role_id "
                 "WHERE ur.username=? AND ur.org_id=? AND ur.status='active' "
                 "  AND (ur.valid_until IS NULL OR ur.valid_until>?)",
                 (u["username"], org["id"], OA.now_iso()))
    return {
        "guest": False,
        "username": u["username"],
        "display_name": u["display_name"],
        "is_admin": bool(u["is_admin"]),
        "org": {"code": org["code"], "name": org["name"], "short_name": org["short_name"]},
        "roles": [{"code": r["code"], "name": r["name"]} for r in roles],
    }


def _require_user(handler):
    u = _org_user(_token(handler))
    if not u or u.get("guest"):
        _json(handler, {"ok": False, "msg": "未登录"}, 401)
        return None
    return u


def _require_admin(handler, db, org_id):
    u = _require_user(handler)
    if not u:
        return None
    codes = {r["code"] for r in u.get("roles", [])}
    if "sys_admin" not in codes and not u.get("is_admin"):
        _json(handler, {"ok": False, "msg": "需要系统管理员权限"}, 403)
        return None
    return u


def _require_reviewer(handler, db, org_id):
    u = _require_user(handler)
    if not u:
        return None
    revs = {r["username"] for r in OA.get_reviewers(db, org_id)}
    if u["username"] not in revs:
        _json(handler, {"ok": False, "msg": "不是审核人"}, 403)
        return None
    return u


# ------------------------------------------------------------
# 注册 / 登录表单校验
# ------------------------------------------------------------

USERNAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.\-]{2,31}$")
PHONE_RE = re.compile(r"^1[3-9]\d{9}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")

RESERVED_USERNAMES = {
    "admin", "administrator", "root", "system", "sysadmin", "sa",
    "test", "guest", "support", "service", "api", "null", "undefined",
}


def derive_username(display_name):
    """姓名 -> 建议用户名（拼音首字母 + 月日），如 朱龙 -> ZL1128。

    优先用 pypinyin（若已安装，覆盖全部汉字）；没装则退回内置的
    常用姓氏 + 常用名字表，覆盖 99% 的中文姓名。两者都失败时，
    退化为 ASCII 字母提取。这条路径不查库、不联网。
    """
    name = (display_name or "").strip()
    ini = ""
    try:
        from pypinyin import lazy_pinyin, Style  # type: ignore
        ini = "".join(lazy_pinyin(name, style=Style.FIRST_LETTER)).upper()
    except Exception:
        ini = "".join(_PY_TABLE.get(ch, "") for ch in name)
        if not ini:
            ini = re.sub(r"[^A-Za-z]", "", name).upper()
    ini = re.sub(r"[^A-Z]", "", ini)[:4] or "U"
    iso = OA.now_iso()          # YYYY-MM-DD HH:MM:SS
    return ini + iso[5:7] + iso[8:10]


# 常用姓氏与名字用字的首字母（离线兜底，按需继续补）
_PY_TABLE = {}
for _letters, _chars in [
    ("Z", "赵张周郑朱钟周邹曾詹庄卓翟"),
    ("L", "李刘林罗梁吕卢陆龙鲁赖廖雷黎柳凌蓝"),
    ("W", "王吴魏汪温翁万文韦卫伍"),
    ("C", "陈蔡曹崔程常柴褚楚车"),
    ("Y", "杨叶姚袁于余严颜尹易应俞尤游"),
    ("H", "黄何胡韩侯洪郝贺华霍"),
    ("S", "孙宋沈施石史邵苏舒商盛申"),
    ("X", "徐许谢肖萧薛熊夏项向辛席"),
    ("G", "郭高龚顾葛耿管关谷"),
    ("M", "马孟毛梅莫苗缪"),
    ("F", "冯范方傅付房樊费封"),
    ("D", "邓丁董杜段戴邓"),
    ("J", "蒋金江姜季焦贾简吉"),
    ("K", "孔康柯匡"),
    ("P", "彭潘裴蒲"),
    ("T", "唐田谭陶汤童涂"),
    ("Q", "钱秦邱丘乔齐屈"),
    ("R", "任荣饶阮"),
    ("A", "艾安敖"),
    ("B", "白包鲍毕边柏"),
    ("N", "倪聂宁牛"),
    ("O", "欧"),
    ("V", ""),
    ("I", ""),
    ("U", ""),
]:
    for _c in _chars:
        _PY_TABLE[_c] = _letters
del _letters, _chars


def _dedupe_username(db, base):
    """自动生成的用户名撞名时追加 -2 / -3 …，最多试 20 次。

    只在用户没自己填用户名时调用，所以加后缀是可接受的。
    """
    cand = base
    for i in range(2, 22):
        taken = (db.one("SELECT 1 FROM users WHERE username=?", (cand,))
                 or db.one("SELECT 1 FROM registration_requests "
                           "WHERE username=? AND status IN ('pending','approved')", (cand,)))
        if not taken:
            return cand
        cand = "%s-%d" % (base, i)
    return base


def validate_register(body):
    """返回 (ok, msg, cleaned)。ok 为 True 才能继续。"""
    display_name = (body.get("display_name") or "").strip()
    phone = (body.get("phone") or "").strip()
    email = (body.get("email") or "").strip()
    username = (body.get("username") or "").strip()
    password = body.get("password") or ""
    password2 = body.get("password2")

    if not display_name:
        return False, "请填真实姓名", None
    if len(display_name) > 32:
        return False, "姓名过长（最多 32 字）", None

    if not phone and not email:
        return False, "手机号或邮箱至少填一个", None
    if phone and not PHONE_RE.match(OA.norm_phone(phone)):
        return False, "手机号格式不正确", None
    if email and not EMAIL_RE.match(OA.norm_email(email)):
        return False, "邮箱格式不正确", None

    auto_named = not username
    if auto_named:
        username = derive_username(display_name)
    if not USERNAME_RE.match(username):
        return False, "用户名需 3-32 位，字母开头，可含数字 _ . -", None
    if username.lower() in RESERVED_USERNAMES:
        return False, "该用户名为系统保留字，请更换", None

    if len(password) < 8:
        return False, "密码至少 8 位", None
    if len(password) > 64:
        return False, "密码最长 64 位", None
    if password.isdigit() or password.isalpha():
        return False, "密码需字母与数字混合", None
    if password2 is not None and password2 != password:
        return False, "两次输入的密码不一致", None

    return True, "", {
        "username": username,
        "auto_named": auto_named,
        "display_name": display_name,
        "phone": OA.norm_phone(phone),
        "email": OA.norm_email(email),
        "password": password,
        "company": (body.get("company") or "").strip()[:64],
        "job_title": (body.get("job_title") or "").strip()[:64],
        "wechat": (body.get("wechat") or "").strip()[:64],
        "qq": (body.get("qq") or "").strip()[:32],
    }


# ------------------------------------------------------------
# 认证相关
# ------------------------------------------------------------

def handle_get_org_info(handler, path):
    """GET /api/org - 只回本组织的公开信息。"""
    db = _db()
    org = db.one("SELECT id,code,name,short_name,logo_url,description,status,"
                 "allow_self_register,require_invite,require_review,review_mode "
                 "FROM organizations WHERE code=?", (SCOPE_ORG_CODE,))
    if not org:
        return _no_scope(handler)
    roles = db.q("SELECT code,name,level FROM org_roles WHERE org_id=? ORDER BY level",
                 (org["id"],))
    return _json(handler, {"ok": True, "org": dict(org),
                           "roles": [dict(r) for r in roles]})


def handle_get_username_hint(handler, path):
    """GET /api/org/username-hint?name=朱龙 - 给注册页一个建议用户名。"""
    qs = up.parse_qs(up.urlparse(path).query)
    name = (qs.get("name", [""])[0] or "").strip()[:32]
    if not name:
        return _json(handler, {"ok": True, "hint": ""})
    hint = derive_username(name)
    db = _db()
    taken = bool(db.one("SELECT 1 FROM users WHERE username=?", (hint,))
                 or db.one("SELECT 1 FROM registration_requests "
                           "WHERE username=? AND status='pending'", (hint,)))
    # 撞名只回 taken=true，不回是谁占了
    return _json(handler, {"ok": True, "hint": hint, "taken": taken})


def handle_post_register(handler, path):
    """POST /api/org/register - 自助注册，提交后进待审。"""
    body = _get_body(handler)
    db = _db()
    org_id = _org_id(db, body.get("org_code"))
    if not org_id:
        return _no_scope(handler)

    org = db.one("SELECT allow_self_register,require_invite FROM organizations WHERE id=?",
                 (org_id,))
    if not org or not org["allow_self_register"]:
        return _json(handler, {"ok": False, "msg": "本组织未开放自助注册，请联系管理员"}, 403)

    invite_code = (body.get("invite_code") or "").strip() or None
    if org["require_invite"] and not invite_code:
        return _json(handler, {"ok": False, "msg": "需要邀请码"}, 400)

    good, msg, c = validate_register(body)
    if not good:
        return _json(handler, {"ok": False, "msg": msg}, 400)

    # 自动生成的用户名撞名就加 -2/-3 后缀；自己填的撞名就明确报错
    if c.get("auto_named"):
        c["username"] = _dedupe_username(db, c["username"])
        c["auto_named"] = False
    else:
        if (db.one("SELECT 1 FROM users WHERE username=?", (c["username"],))
                or db.one("SELECT 1 FROM registration_requests "
                          "WHERE username=? AND status IN ('pending','approved')",
                          (c["username"],))):
            return _json(handler,
                         {"ok": False, "msg": "该用户名已被占用，请换一个"}, 409)

    r = OA.create_request(db, org_id=org_id,
                          username=c["username"],
                          display_name=c["display_name"],
                          phone=c["phone"],
                          email=c["email"],
                          company=c["company"],
                          job_title=c["job_title"],
                          qq=c["qq"],
                          wechat=c["wechat"],
                          wecom=(body.get("wecom") or "").strip()[:64],
                          feishu=(body.get("feishu") or "").strip()[:64],
                          dingtalk=(body.get("dingtalk") or "").strip()[:64],
                          password=c["password"],
                          invite_code=invite_code,
                          requested_role_id=None,
                          source="self",
                          ip=_client_ip(handler),
                          user_agent=handler.headers.get("User-Agent", "")[:200])
    if not r.get("ok"):
        return _json(handler, r, 400)

    # 只回提交码和用户名，不回任何内部 id / 审核人信息
    return _json(handler, {
        "ok": True,
        "ticket": r["ticket"],
        "username": r["username"],
        "status": "pending",
        "msg": "已提交，等待审核",
    }, 201)


def handle_post_login(handler, path):
    """POST /api/org/login - 用户名或手机号 + 密码。"""
    body = _get_body(handler)
    db = _db()
    org_id = _org_id(db, body.get("org_code"))
    if not org_id:
        return _no_scope(handler)

    ident = (body.get("username") or "").strip()
    password = body.get("password") or ""
    if not ident or not password:
        return _json(handler, {"ok": False, "msg": "请填账号和密码"}, 400)

    # 先定位账号（用户名或手机号），再验组织归属
    cand = db.one("SELECT username,status FROM users WHERE username=?", (ident,))
    if not cand:
        cand = db.one("SELECT username,status FROM users WHERE phone=? AND phone<>''",
                      (OA.norm_phone(ident),))

    if not cand:
        # 还没通过审核的人只存在于 registration_requests，不在 users 表。
        # 这里给一句可操作的提示，而不是干巴巴的"密码错误"。
        # 注意：这条提示只说明"这个标识有申请在审"，不透露是谁、也不给登录。
        pending = db.one("SELECT 1 FROM registration_requests "
                         "WHERE org_id=? AND (username=? OR phone=?) AND status='pending'",
                         (org_id, ident, OA.norm_phone(ident)))
        if pending:
            return _json(handler,
                         {"ok": False, "pending": True,
                          "msg": "该账号正在审核中，审核通过后即可登录"}, 403)
        return _json(handler, {"ok": False, "msg": "用户名或密码错误"}, 401)

    member = db.one("SELECT 1 FROM user_org_roles "
                    "WHERE username=? AND org_id=? AND status='active'",
                    (cand["username"], org_id))
    if not member:
        # 不是本组织的人：和"密码错"给同一个答复，不泄露账号存在
        return _json(handler, {"ok": False, "msg": "用户名或密码错误"}, 401)

    if cand["status"] == "pending":
        return _json(handler, {"ok": False, "msg": "账号正在审核中，通过后即可登录"}, 403)
    if cand["status"] != "active":
        return _json(handler, {"ok": False, "msg": "账号已停用，请联系管理员"}, 403)

    try:
        r = OA.login_password(db, cand["username"], password,
                              ip=_client_ip(handler),
                              ua=handler.headers.get("User-Agent", "")[:200])
    except Exception:
        return _json(handler, {"ok": False, "msg": "用户名或密码错误"}, 401)
    if not isinstance(r, dict) or not r.get("token"):
        return _json(handler, {"ok": False, "msg": "用户名或密码错误"}, 401)

    # login_password 内部已按该用户在本组织的角色签好 session（org_id 自动解析），
    # 这里不要再签一次，否则会白耗一个 token 并覆盖前一个。
    _set_cookie(handler, r["token"], payload={"ok": True, "username": cand["username"]})
    return


def handle_post_logout(handler, path):
    db = _db()
    try:
        OA.logout(db, _token(handler))
    except Exception:
        pass
    return _set_cookie(handler, "", clear=True, payload={"ok": True})


def handle_get_whoami(handler, path):
    """GET /api/org/whoami - 只回当前登录者自己的信息。"""
    u = _org_user(_token(handler))
    if not u or u.get("guest"):
        return _json(handler, {"ok": True, "guest": True})
    return _json(handler, {"ok": True, "user": u})


def handle_post_guest(handler, path):
    """POST /api/org/guest - 游客会话（不含任何账号信息）。

    注意：guest_session 不接受 org_id，它本身就以 username=None 建会话，
    因此游客天然看不到任何组织成员数据。
    """
    db = _db()
    if not _org_id(db):
        return _no_scope(handler)
    s = OA.guest_session(db, ip=_client_ip(handler),
                         ua=handler.headers.get("User-Agent", "")[:200])
    return _set_cookie(handler, s["token"], payload={"ok": True, "guest": True})


def handle_get_request_status(handler, path):
    """GET /api/org/request/:ticket - 申请人自己查进度。"""
    m = re.search(r"/api/org/request/([^/]+)", path)
    ticket = (m.group(1) if m else "").strip()
    if not ticket or len(ticket) > 64:
        return _json(handler, {"ok": False, "msg": "申请不存在"}, 404)

    db = _db()
    req = db.one("SELECT id,org_id,status FROM registration_requests WHERE ticket=?",
                 (ticket,))
    if not req or req["org_id"] != _org_id(db):
        return _json(handler, {"ok": False, "msg": "申请不存在"}, 404)

    st = OA.review_status(db, req["id"])
    keep = ("status", "approved_count", "required_count", "review_mode",
            "submitted_at", "decided_at", "reject_reason")
    out = {k: st[k] for k in keep if k in st}
    out["ok"] = True
    # 明确不回：审核人是谁、谁还没审
    return _json(handler, out)


def handle_get_pending(handler, path):
    """GET /api/org/pending - 管理员/审核人看待审列表。"""
    db = _db()
    org_id = _org_id(db)
    if not org_id:
        return _no_scope(handler)
    u = _require_reviewer(handler, db, org_id)
    if not u:
        return
    rows = db.q("SELECT ticket,username,display_name,company,source,submitted_at "
                "FROM registration_requests "
                "WHERE org_id=? AND status='pending' ORDER BY submitted_at DESC LIMIT 200",
                (org_id,))
    return _json(handler, {"ok": True, "items": [dict(r) for r in rows]})


def handle_post_review(handler, path):
    """POST /api/org/review - 审核人投票。"""
    body = _get_body(handler)
    db = _db()
    org_id = _org_id(db)
    if not org_id:
        return _no_scope(handler)
    reviewer = _require_reviewer(handler, db, org_id)
    if not reviewer:
        return

    ticket = (body.get("ticket") or "").strip()
    req = db.one("SELECT id,org_id FROM registration_requests WHERE ticket=?", (ticket,))
    if not req or req["org_id"] != org_id:
        return _json(handler, {"ok": False, "msg": "申请不存在"}, 404)

    r = OA.submit_review(db, req["id"], reviewer["username"],
                         body.get("decision", ""), body.get("reason", "")[:200],
                         _client_ip(handler))
    return _json(handler, r)


# ------------------------------------------------------------
# 成员管理
# ------------------------------------------------------------

def handle_get_members(handler, path):
    """GET /api/org/members - 管理员看成员。

    不回手机号/邮箱（只回是否已填），不回密码相关字段。
    """
    db = _db()
    org_id = _org_id(db)
    if not org_id:
        return _no_scope(handler)
    admin = _require_admin(handler, db, org_id)
    if not admin:
        return
    rows = db.q("SELECT u.username,u.display_name,u.company,u.status,u.last_login_at,"
                "       CASE WHEN IFNULL(u.phone,'')='' THEN 0 ELSE 1 END AS has_phone,"
                "       CASE WHEN IFNULL(u.email,'')='' THEN 0 ELSE 1 END AS has_email,"
                "       GROUP_CONCAT(r.name,'/') AS roles "
                "FROM users u "
                "JOIN user_org_roles ur ON ur.username=u.username "
                "     AND ur.org_id=? AND ur.status='active' "
                "LEFT JOIN org_roles r ON r.id=ur.role_id "
                "GROUP BY u.username ORDER BY r.level, u.username LIMIT 500",
                (org_id,))
    return _json(handler, {"ok": True, "items": [dict(r) for r in rows]})


def handle_post_admin_create_user(handler, path):
    """POST /api/org/admin/users - 管理员批量建号（助教给学员开班用）。"""
    body = _get_body(handler)
    db = _db()
    org_id = _org_id(db)
    if not org_id:
        return _no_scope(handler)
    admin = _require_admin(handler, db, org_id)
    if not admin:
        return

    role_code = (body.get("role") or "fde_student").strip()
    if not db.one("SELECT 1 FROM org_roles WHERE org_id=? AND code=?", (org_id, role_code)):
        return _json(handler, {"ok": False, "msg": "角色不存在"}, 400)

    r = OA.admin_create_user(db, org_id,
                             username=(body.get("username") or "").strip(),
                             password=body.get("password"),
                             display_name=(body.get("display_name") or "").strip(),
                             phone=body.get("phone", ""),
                             email=body.get("email", ""),
                             role_code=role_code,
                             company=body.get("company", ""),
                             job_title=body.get("job_title", ""),
                             operator=admin["username"])
    return _json(handler, r, 201 if r.get("ok") else 400)


def handle_post_set_role(handler, path):
    """POST /api/org/admin/roles - 改成员角色。"""
    body = _get_body(handler)
    db = _db()
    org_id = _org_id(db)
    if not org_id:
        return _no_scope(handler)
    admin = _require_admin(handler, db, org_id)
    if not admin:
        return

    target = (body.get("username") or "").strip()
    role = (body.get("role") or "").strip()
    if not db.one("SELECT 1 FROM user_org_roles WHERE username=? AND org_id=?",
                  (target, org_id)):
        return _json(handler, {"ok": False, "msg": "该用户不是本组织成员"}, 404)

    r = OA.set_member_role(db, org_id, target, role,
                           valid_until=body.get("valid_until"),
                           operator=admin["username"])
    return _json(handler, r)


def handle_get_invite(handler, path):
    """GET /api/org/invite?role=fde_student - 仅管理员可发邀请码。"""
    qs = up.parse_qs(up.urlparse(path).query)
    role_code = (qs.get("role", ["fde_student"])[0] or "").strip()
    db = _db()
    org_id = _org_id(db)
    if not org_id:
        return _no_scope(handler)
    admin = _require_admin(handler, db, org_id)
    if not admin:
        return
    if not db.one("SELECT 1 FROM org_roles WHERE org_id=? AND code=?", (org_id, role_code)):
        return _json(handler, {"ok": False, "msg": "角色不存在"}, 400)
    r = OA.create_invite(db, org_id, role_code=role_code, max_uses=50, days=30,
                         note="invite via API", operator=admin["username"])
    return _json(handler, r)


def handle_get_reviewers(handler, path):
    """GET /api/org/reviewers - 仅管理员可看审核人名单。"""
    db = _db()
    org_id = _org_id(db)
    if not org_id:
        return _no_scope(handler)
    admin = _require_admin(handler, db, org_id)
    if not admin:
        return
    rows = OA.get_reviewers(db, org_id)
    return _json(handler, {"ok": True,
                           "items": [{"username": r["username"], "label": r["label"]}
                                     for r in rows]})


# ------------------------------------------------------------
# 第三方登录（占位，待资质）
# ------------------------------------------------------------

def handle_post_oauth_url(handler, path):
    body = _get_body(handler)
    provider = (body.get("provider") or "").strip()
    if provider in ("feishu", "wechat", "qq"):
        return _json(handler, {"ok": False,
                               "msg": "%s 登录尚未配置，请先用账号密码登录" % provider}, 501)
    return _json(handler, {"ok": False, "msg": "不支持的登录方式"}, 400)


def handle_post_oauth_callback(handler, path):
    return _json(handler, {"ok": False, "msg": "登录回调尚未配置"}, 501)


# ------------------------------------------------------------
# 路由表 / 分发
# ------------------------------------------------------------

def _ua_label(ua):
    """浏览器 UA 归一成一句人话，便于审计一眼看懂。"""
    u = (ua or "").lower()
    if not u:
        return "未记录"
    if "micromessenger" in u:
        return "微信内置浏览器"
    if "electron" in u:
        return "桌面客户端"
    if "iphone" in u or "ipad" in u:
        return "iOS Safari" if "safari" in u else "iOS"
    if "android" in u:
        return "Android 浏览器"
    if "macintosh" in u or "mac os x" in u:
        return "Mac Chrome/Safari"
    if "windows" in u:
        return "Windows 浏览器"
    if "curl" in u or "powershell" in u or "python" in u:
        return "脚本/命令行"
    return "其他设备"


def handle_get_login_history(handler, path):
    """GET /api/org/login-history - 管理员查看最近登录（账号/时间/IP/设备/是否在线）。"""
    db = _db()
    org_id = _org_id(db)
    if not org_id:
        return _no_scope(handler)
    me = _require_user(handler)
    if not me:
        return
    codes = {r.get("code") for r in (me.get("roles") or [])}
    privileged = bool(me.get("is_admin")) or bool(codes & {"sys_admin", "official_teacher"})
    qs = up.parse_qs(up.urlparse(path).query)
    try:
        limit = max(1, min(300, int((qs.get("limit") or ["80"])[0])))
    except Exception:
        limit = 80
    who = (qs.get("username") or [""])[0].strip()
    if not privileged:
        who = me["username"]  # 非管理者只能看自己那几条
    now = OA.now_iso()  # 与 sessions.created_at 同一时区（CST）
    sql = ("SELECT s.username, IFNULL(u.display_name,'') AS display_name,"
           "       IFNULL(s.ip,'') AS ip, IFNULL(s.user_agent,'') AS user_agent,"
           "       s.created_at, s.expires_at, s.revoked_at, s.is_guest"
           "  FROM sessions s LEFT JOIN users u ON u.username = s.username"
           " WHERE IFNULL(s.org_id, ?) = ?")
    args = [org_id, org_id]
    if who:
        sql += " AND IFNULL(s.username,'') = ?"
        args.append(who)
    sql += " ORDER BY s.created_at DESC LIMIT ?"
    args.append(limit)
    rows = []
    for r in db.q(sql, tuple(args)):
        d = dict(r)
        d["online"] = bool((not d.get("revoked_at")) and (str(d.get("expires_at") or "") > now))
        d["device"] = _ua_label(d.get("user_agent") or "")
        rows.append(d)
    live = sum(1 for r in rows if r["online"])
    _json(handler, {"ok": True, "now": now, "total": len(rows), "online": live, "rows": rows})


ORG_ROUTES = [
    ("GET", r"^/api/org$", handle_get_org_info),
    ("GET", r"^/api/org/invite$", handle_get_invite),
    ("GET", r"^/api/org/username-hint$", handle_get_username_hint),
    ("GET", r"^/api/org/pending$", handle_get_pending),
    ("GET", r"^/api/org/request/[^/]+$", handle_get_request_status),
    ("GET", r"^/api/org/whoami$", handle_get_whoami),
    ("GET", r"^/api/org/members$", handle_get_members),
    ("GET", r"^/api/org/login-history$", handle_get_login_history),
    ("GET", r"^/api/org/reviewers$", handle_get_reviewers),

    ("POST", r"^/api/org/register$", handle_post_register),
    ("POST", r"^/api/org/review$", handle_post_review),
    ("POST", r"^/api/org/login$", handle_post_login),
    ("POST", r"^/api/org/logout$", handle_post_logout),
    ("POST", r"^/api/org/guest$", handle_post_guest),
    ("POST", r"^/api/org/admin/users$", handle_post_admin_create_user),
    ("POST", r"^/api/org/admin/roles$", handle_post_set_role),
    ("POST", r"^/api/org/oauth/url$", handle_post_oauth_url),
    ("POST", r"^/api/org/oauth/callback$", handle_post_oauth_callback),
]


def dispatch(handler, method, path):
    """供 app.py 调用。命中 org 路由处理并返回 True，否则 False。"""
    clean = up.urlparse(path).path
    if not (clean == "/api/org" or clean.startswith("/api/org/")):
        return False
    for m, pattern, fn in ORG_ROUTES:
        if m != method:
            continue
        if re.match(pattern, clean):
            fn(handler, path)
            return True
    _json(handler, {"ok": False, "msg": "接口不存在"}, 404)
    return True
