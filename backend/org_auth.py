#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
小仁同学 · 多租户账号中心
===========================

纯标准库，可独立运行，也可作为模块挂进 app.py。

用法
----
# 初始化库 + 建组织 + 建角色
python org_auth.py init --db ./data/org_auth.sqlite3

# 起本地测试服务（仅开发用）
python org_auth.py serve --db ./data/org_auth.sqlite3 --port 8899

# 建邀请码
python org_auth.py invite --db ... --role fde_student --uses 50 --days 7

# 看待审列表
python org_auth.py pending --db ...

设计要点
--------
· 严格三人会签（review_mode='all'）
· 第三方登录统一走 identity_bindings 映射
· 游客 session 存在 sessions 表，is_guest=1
· 所有敏感操作写 audit_log
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import sqlite3
import string
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

CST = timezone(timedelta(hours=8))

# 角色预置表：(code, name, level, is_system, sort, default_perms)
DEFAULT_ROLES = [
    ("sys_admin", "系统管理员", 0, 1, 10,
     {"can_view": 1, "can_manage_data": 1, "can_manage_ads": 1, "can_manage_leads": 1,
      "can_manage_alerts": 1, "can_manage_inventory": 1, "can_manage_fin": 1,
      "can_manage_admin": 1, "can_view_knowledge": 1}),
    ("official_teacher", "官方老师", 10, 1, 20,
     {"can_view": 1, "can_view_knowledge": 1}),
    ("fde_instructor", "FDE讲师", 20, 0, 30,
     {"can_view": 1, "can_manage_data": 1, "can_manage_leads": 1, "can_view_knowledge": 1}),
    ("fde_assistant", "FDE助教", 30, 0, 40,
     {"can_view": 1, "can_manage_data": 1, "can_manage_leads": 1, "can_view_knowledge": 1}),
    ("geek", "极客", 40, 0, 50,
     {"can_view": 1, "can_view_knowledge": 1}),
    ("hackathon", "黑客松", 45, 0, 60,
     {"can_view": 1, "can_view_knowledge": 1}),
    ("fde_student", "FDE学员", 50, 0, 70,
     {"can_view": 1, "can_view_knowledge": 1}),
]


# ────────────────────────────────────────────────────────────
# 工具
# ────────────────────────────────────────────────────────────

def now_iso() -> str:
    return datetime.now(CST).strftime("%Y-%m-%d %H:%M:%S")


def add_days(days: int) -> str:
    return (datetime.now(CST) + timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")


def hash_password(password: str, salt: str | None = None):
    """与现有 app.py 保持一致的 sha256+盐。"""
    salt = salt or secrets.token_hex(16)
    digest = hashlib.sha256((salt + password).encode("utf-8")).hexdigest()
    return digest, salt


def check_password(password: str, salt: str, expected: str) -> bool:
    if not salt or not expected:
        return False
    got, _ = hash_password(password, salt)
    return secrets.compare_digest(got, expected)


def norm_phone(p: str) -> str:
    return re.sub(r"\D", "", p or "")


def norm_email(e: str) -> str:
    return (e or "").strip().lower()


def make_username(base: str, conn: sqlite3.Connection) -> str:
    """从邮箱/手机/昵称生成唯一 username。"""
    base = re.sub(r"[^a-zA-Z0-9]", "", base or "") or "user"
    base = base[:20]
    cand, i = base, 1
    while conn.execute("SELECT 1 FROM users WHERE username=?", (cand,)).fetchone():
        i += 1
        cand = f"{base}{i}"
    return cand


def make_ticket() -> str:
    """申请号：FDE-XXXXXXXX（避开易混字符）"""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "FDE-" + "".join(secrets.choice(alphabet) for _ in range(8))


class DB:
    def __init__(self, path: str):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA journal_mode=WAL")

    def q(self, sql, args=()):
        return self.conn.execute(sql, args).fetchall()

    def one(self, sql, args=()):
        return self.conn.execute(sql, args).fetchone()

    def ex(self, sql, args=()):
        cur = self.conn.execute(sql, args)
        self.conn.commit()
        return cur

    def audit(self, actor, action, target=None, detail=None, org_id=None, ip=None):
        self.ex("INSERT INTO audit_log(actor,org_id,action,target,detail,ip,created_at)"
                " VALUES(?,?,?,?,?,?,?)",
                (actor, org_id, action, target,
                 json.dumps(detail, ensure_ascii=False) if detail else None,
                 ip, now_iso()))


# ────────────────────────────────────────────────────────────
# 初始化
# ────────────────────────────────────────────────────────────

def run_schema(db: DB, schema_path: str):
    sql = Path(schema_path).read_text(encoding="utf-8")
    db.conn.executescript(sql)
    db.conn.commit()


def ensure_org(db: DB, code: str, name: str, short_name: str = "",
               require_invite: int = 0, allow_self: int = 1,
               review_mode: str = "all", created_by: str = None) -> int:
    row = db.one("SELECT id FROM organizations WHERE code=?", (code,))
    if row:
        return row["id"]
    db.ex("""INSERT INTO organizations
             (code,name,short_name,status,allow_self_register,require_invite,
              require_review,review_mode,created_by,created_at)
             VALUES(?,?,?,'active',?,?,1,?,?,?)""",
          (code, name, short_name, allow_self, require_invite, review_mode,
           created_by, now_iso()))
    return db.one("SELECT id FROM organizations WHERE code=?", (code,))["id"]


def ensure_roles(db: DB, org_id: int):
    for code, name, level, is_system, sort, perms in DEFAULT_ROLES:
        exists = db.one("SELECT id FROM org_roles WHERE org_id=? AND code=?",
                        (org_id, code))
        if exists:
            continue
        db.ex("""INSERT INTO org_roles
                 (org_id,code,name,level,is_system,status,sort_order,
                  default_perms,created_at)
                 VALUES(?,?,?,?,?,'active',?,?,?)""",
              (org_id, code, name, level, is_system, sort,
               json.dumps(perms, ensure_ascii=False), now_iso()))


# 三人会签固定名单（2026-11-28 由 owner 拍板，对应线上真实账号）
#   owner01  = 管理员        （线上 users 表已存在，TA Lead / owner@example.com）
#   ops01   = 运营工作号  （线上 users 表已存在，成员制）
#   sysadmin01   = 系统管理员  （线上 users 表已存在，is_admin=1）
# 三者的 username 必须互不相同，否则 UNIQUE(request_id, reviewer)
# 会挡住重复投票，永远凑不齐 3 票，申请会被永久卡在 pending。
OFFICIAL_REVIEWERS = [
    ("owner01", "管理员"),
    ("ops01", "运营工作号"),
    ("sysadmin01", "系统管理员"),
]

# 会签角色 → 组织内角色代码
REVIEWER_ORG_ROLE = "sys_admin"


def ensure_reviewers(db: DB, org_id: int, reviewers=None):
    """reviewers: [(username, label), ...]；默认写 OFFICIAL_REVIEWERS"""
    reviewers = reviewers or OFFICIAL_REVIEWERS
    for username, label in reviewers:
        exists = db.one("SELECT id FROM org_reviewers WHERE org_id=? AND username=?",
                        (org_id, username))
        if exists:
            continue
        db.ex("""INSERT INTO org_reviewers(org_id,username,label,status,created_at)
                 VALUES(?,?,?,'active',?)""",
              (org_id, username, label, now_iso()))


def check_reviewer_distinct(db: DB, org_id: int):
    """健康检查：会签人必须 ≥2 个不同账号，且 review_mode='all' 时应 ≥3。
    返回 (ok, msg_list)。"""
    rows = get_reviewers(db, org_id)
    uniq = {r["username"] for r in rows}
    msgs = []
    org = db.one("SELECT review_mode FROM organizations WHERE id=?", (org_id,))
    mode = org["review_mode"] if org else "all"
    if mode == "all":
        if len(uniq) < 3:
            msgs.append(f"review_mode=all 需要 3 个不同审核人，当前只有 {len(uniq)} 个：{sorted(uniq)}")
    elif len(uniq) < 1:
        msgs.append("至少需要 1 个审核人")
    if len(rows) != len(uniq):
        msgs.append("org_reviewers 表内存在重复 username 行，会影响 need 计数")
    return (len(msgs) == 0), msgs


def ensure_reviewer_membership(db: DB, org_id: int):
    """把审核人写成该组织的 sys_admin 角色成员，
    避免出现「能审但进不了组织」的怪状态。"""
    role = db.one("SELECT id FROM org_roles WHERE org_id=? AND code=?",
                  (org_id, REVIEWER_ORG_ROLE))
    if not role:
        return 0
    n = 0
    for r in get_reviewers(db, org_id):
        db.ex("""INSERT INTO user_org_roles
                 (username,org_id,role_id,status,granted_by,granted_at)
                 VALUES(?,?,?,'active','system',?)
                 ON CONFLICT(username,org_id,role_id) DO UPDATE SET
                   status='active'""",
              (r["username"], org_id, role["id"], now_iso()))
        n += 1
    return n


def cmd_init(args):
    db = DB(args.db)
    schema = args.schema or str(Path(__file__).parent / "org_auth_schema.sql")
    run_schema(db, schema)
    print("✓ 表结构就绪")

    org_id = ensure_org(db, "tencent_cloud_dev_community", "腾讯云开发者社区",
                        "腾讯云社区", created_by="system")
    print(f"✓ 组织：腾讯云开发者社区 (id={org_id})")

    ensure_roles(db, org_id)
    roles = db.q("SELECT code,name,level FROM org_roles WHERE org_id=? ORDER BY level",
                 (org_id,))
    print(f"✓ 角色 {len(roles)} 个：")
    for r in roles:
        print(f"    {r['code']:20} {r['name']:8} level={r['level']}")

    if args.reviewers:
        pairs = [tuple(x.split(":", 1)) if ":" in x else (x, x)
                 for x in args.reviewers.split(",")]
    else:
        pairs = OFFICIAL_REVIEWERS
    ensure_reviewers(db, org_id, pairs)
    print(f"✓ 审核人 {len(pairs)} 个：")
    for u, lab in pairs:
        print(f"    {u:14} {lab}")

    # 审核人 = 该组织 sys_admin，避免「能审但进不了组织」
    nmem = ensure_reviewer_membership(db, org_id)
    print(f"✓ 已把 {nmem} 位审核人写为 {REVIEWER_ORG_ROLE}")

    ok, msgs = check_reviewer_distinct(db, org_id)
    if not ok:
        print("✗ 会签健康检查未通过：")
        for m in msgs:
            print(f"    · {m}")
    else:
        print("✓ 会签健康检查通过（3 个不同账号，全票制）")

    # 租户同步
    for code, name in (("example", "示例集团"), ("example_sub", "示例子公司"),
                       ("tencent_cloud_dev_community", "腾讯云开发者社区")):
        db.ex("INSERT OR IGNORE INTO tenants(code,name,org_id,status,created_at)"
              " VALUES(?,?,?,'active',?)",
              (code, name, org_id if code == "tencent_cloud_dev_community" else None,
               now_iso()))
    print("✓ 租户同步完成")
    return 0


# ────────────────────────────────────────────────────────────
# 审核人
# ────────────────────────────────────────────────────────────

def get_reviewers(db: DB, org_id: int):
    return db.q("SELECT username,label FROM org_reviewers"
                " WHERE org_id=? AND status='active'", (org_id,))


# ────────────────────────────────────────────────────────────
# 注册
# ────────────────────────────────────────────────────────────

def verify_invite(db: DB, code: str):
    """返回 (ok, role_id, msg)"""
    if not code:
        return False, None, "邀请码为空"
    row = db.one("SELECT * FROM invite_codes WHERE code=?", (code.strip().upper(),))
    if not row:
        return False, None, "邀请码不存在"
    if row["status"] != "active":
        return False, None, f"邀请码已{row['status']}"
    if row["expires_at"] and row["expires_at"] < now_iso():
        db.ex("UPDATE invite_codes SET status='expired' WHERE id=?", (row["id"],))
        return False, None, "邀请码已过期"
    if row["max_uses"] and row["used_count"] >= row["max_uses"]:
        return False, None, "邀请码已用尽"
    return True, row["role_id"], "ok"


def create_request(db: DB, *, org_id: int, username: str = None,
                   display_name: str = "", phone: str = "", email: str = "",
                   company: str = "", job_title: str = "",
                   wecom: str = "", feishu: str = "", dingtalk: str = "",
                   qq: str = "", wechat: str = "",
                   password: str = None, invite_code: str = None,
                   requested_role_id: int = None, source: str = "self",
                   provider: str = None, provider_uid: str = None,
                   ip: str = "", user_agent: str = "") -> dict:
    """建注册申请。返回 {ok, id, ticket, status, msg}"""
    phone, email = norm_phone(phone), norm_email(email)

    if not phone and not email and not provider_uid:
        return {"ok": False, "msg": "手机号、邮箱、第三方账号至少填一个"}

    role_id = requested_role_id
    if invite_code:
        ok, rid, msg = verify_invite(db, invite_code)
        if not ok:
            return {"ok": False, "msg": msg}
        role_id = rid or role_id
        invite_code = invite_code.strip().upper()

    if not role_id:
        r = db.one("SELECT id FROM org_roles WHERE org_id=? AND code='fde_student'",
                   (org_id,))
        role_id = r["id"] if r else None

    # username
    if not username:
        basis = email.split("@")[0] if email else (phone or provider_uid or "user")
        username = make_username(basis, db.conn)
    username = username.strip()

    # 已存在？直接拒绝（避免重复注册）
    if db.one("SELECT 1 FROM users WHERE username=?", (username,)):
        return {"ok": False, "msg": f"用户名 {username} 已被占用"}

    dup = db.one("""SELECT id,status,ticket FROM registration_requests
                    WHERE org_id=? AND username=?""", (org_id, username))
    if dup:
        if dup["status"] == "pending":
            return {"ok": False, "msg": "该用户名已有待审申请",
                    "ticket": dup["ticket"], "id": dup["id"]}
        if dup["status"] == "approved":
            return {"ok": False, "msg": "该用户名已通过审核"}

    ph, salt = (None, None)
    if password:
        if len(password) < 8:
            return {"ok": False, "msg": "密码至少 8 位"}
        ph, salt = hash_password(password)

    ticket = make_ticket()
    try:
        cur = db.ex("""INSERT INTO registration_requests
            (org_id,username,display_name,phone,email,qq,wechat,wecom,feishu,dingtalk,
             company,job_title,source,provider,provider_uid,invite_code,
             requested_role_id,password_hash,salt,status,submitted_at,ip,user_agent,ticket)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'pending',?,?,?,?)""",
            (org_id, username, display_name, phone, email, qq, wechat, wecom, feishu,
             dingtalk, company, job_title, source, provider, provider_uid,
             invite_code, role_id, ph, salt, now_iso(), ip, user_agent, ticket))
        rid = cur.lastrowid
    except sqlite3.IntegrityError as e:
        return {"ok": False, "msg": f"冲突：{e}"}

    # 走邀请码的先占位（通过后才真正 +1）
    db.audit(username, "register_request", target=f"req:{rid}",
             detail={"source": source, "provider": provider, "invite": invite_code,
                     "role_id": role_id}, org_id=org_id, ip=ip)
    return {"ok": True, "id": rid, "ticket": ticket, "status": "pending",
            "username": username, "msg": "已提交，等待审核"}


def review_status(db: DB, request_id: int) -> dict:
    """算当前审核进度。"""
    req = db.one("SELECT * FROM registration_requests WHERE id=?", (request_id,))
    if not req:
        return {"ok": False, "msg": "申请不存在"}
    org = db.one("SELECT * FROM organizations WHERE id=?", (req["org_id"],))
    reviewers = get_reviewers(db, req["org_id"])
    reviews = db.q("SELECT reviewer,reviewer_label,decision,reason,reviewed_at"
                   " FROM registration_reviews WHERE request_id=?", (request_id,))

    need = len(reviewers)
    done = len(reviews)
    rejected = [r for r in reviews if r["decision"] == "reject"]
    approved = [r for r in reviews if r["decision"] == "approve"]
    remaining = [r["username"] for r in reviewers
                 if r["username"] not in {x["reviewer"] for x in reviews}]

    if req["status"] != "pending":
        verdict = req["status"]
    elif rejected:
        verdict = "will_reject"
    elif need and done >= need:
        verdict = "will_approve"
    else:
        verdict = "pending"

    return {"ok": True, "request": dict(req), "org": dict(org),
            "need": need, "done": done, "approved": len(approved),
            "rejected": len(rejected), "remaining": remaining,
            "reviews": [dict(r) for r in reviews], "verdict": verdict,
            "mode": org["review_mode"] if org else "all"}


def submit_review(db: DB, request_id: int, reviewer: str,
                  decision: str, reason: str = "", ip: str = "") -> dict:
    """投一票，票齐后自动落账。"""
    st = review_status(db, request_id)
    if not st["ok"]:
        return st
    req = st["request"]
    if req["status"] != "pending":
        return {"ok": False, "msg": f"申请已是 {req['status']}，不能再审"}

    reviewers = get_reviewers(db, req["org_id"])
    labels = {r["username"]: r["label"] for r in reviewers}
    if reviewer not in labels:
        return {"ok": False, "msg": "你不是本组织的审核人"}

    try:
        db.ex("""INSERT INTO registration_reviews
                 (request_id,reviewer,reviewer_label,decision,reason,reviewed_at)
                 VALUES(?,?,?,?,?,?)""",
              (request_id, reviewer, labels[reviewer], decision, reason, now_iso()))
    except sqlite3.IntegrityError:
        return {"ok": False, "msg": "你已审过这条申请"}

    db.audit(reviewer, f"review_{decision}", target=f"req:{request_id}",
             detail={"reason": reason}, org_id=req["org_id"], ip=ip)

    st = review_status(db, request_id)

    # 任一否决 → 立即驳回
    if decision == "reject":
        finish_reject(db, req, reason or f"{labels[reviewer]} 否决")
        return {"ok": True, "verdict": "rejected",
                "msg": f"已驳回（{labels[reviewer]} 投否决）"}

    # 全票通过 → 开账号
    if st["done"] >= st["need"] and st["rejected"] == 0:
        finish_approve(db, req, reviewer)
        return {"ok": True, "verdict": "approved",
                "msg": f"三人全票通过，账号 {req['username']} 已开通"}

    return {"ok": True, "verdict": "pending",
            "msg": f"已记录。还差 {st['need'] - st['done']} 人："
                   f"{'、'.join(st['remaining'])}",
            "remaining": st["remaining"]}


def finish_approve(db: DB, req: sqlite3.Row, actor: str):
    """通过：建 user + 角色 + 绑定 + 邀请码计数，同一事务。"""
    try:
        db.conn.execute("BEGIN")

        exists = db.conn.execute("SELECT 1 FROM users WHERE username=?",
                                 (req["username"],)).fetchone()
        if not exists:
            db.conn.execute("""INSERT INTO users
                (username,salt,password_hash,is_admin,display_name,email,phone,
                 qq,wechat,wecom,feishu_open_id,dingtalk_id,company,job_title,
                 primary_org_id,status,created_at)
                VALUES(?,?,?,0,?,?,?,?,?,?,?,?,?,?,?,'active',?)""",
                (req["username"], req["salt"], req["password_hash"],
                 req["display_name"], req["email"], req["phone"], req["qq"],
                 req["wechat"], req["wecom"], req["feishu"], req["dingtalk"],
                 req["company"], req["job_title"], req["org_id"], now_iso()))
        else:
            db.conn.execute("""UPDATE users SET status='active',
                salt=COALESCE(?,salt), password_hash=COALESCE(?,password_hash),
                primary_org_id=?, updated_at=? WHERE username=?""",
                (req["salt"], req["password_hash"], req["org_id"],
                 now_iso(), req["username"]))

        db.conn.execute("""INSERT OR IGNORE INTO user_org_roles
            (username,org_id,role_id,status,granted_by,granted_at)
            VALUES(?,?,?,'active',?,?)""",
            (req["username"], req["org_id"], req["requested_role_id"],
             actor, now_iso()))

        if req["provider"] and req["provider_uid"]:
            db.conn.execute("""INSERT OR REPLACE INTO identity_bindings
                (username,provider,provider_uid,bound_at)
                VALUES(?,?,?,?)""",
                (req["username"], req["provider"], req["provider_uid"], now_iso()))

        if req["invite_code"]:
            db.conn.execute("""UPDATE invite_codes
                SET used_count=used_count+1 WHERE code=?""", (req["invite_code"],))

        db.conn.execute("""UPDATE registration_requests
            SET status='approved', decided_at=? WHERE id=?""",
            (now_iso(), req["id"]))
        db.conn.execute("""INSERT INTO audit_log(actor,org_id,action,target,created_at)
            VALUES(?,?,'approved',?,?)""",
            (actor, req["org_id"], f"req:{req['id']}", now_iso()))
        db.conn.commit()
    except Exception as e:
        db.conn.rollback()
        raise


def finish_reject(db: DB, req: sqlite3.Row, reason: str):
    db.ex("""UPDATE registration_requests
             SET status='rejected', decided_at=?, reject_reason=? WHERE id=?""",
          (now_iso(), reason, req["id"]))
    db.ex("""INSERT INTO audit_log(actor,org_id,action,target,detail,created_at)
             VALUES('system',?,'rejected',?,?,?)""",
          (req["org_id"], f"req:{req['id']}", reason, now_iso()))


# ────────────────────────────────────────────────────────────
# 登录
# ────────────────────────────────────────────────────────────

def login_password(db: DB, username: str, password: str,
                   ip: str = "", ua: str = "") -> dict:
    u = db.one("SELECT * FROM users WHERE username=?", (username,))
    if not u:
        u = db.one("SELECT * FROM users WHERE phone=? AND phone<>''",
                   (norm_phone(username),))
    if not u:
        return {"ok": False, "msg": "用户名或密码错误"}
    if u["status"] != "active":
        return {"ok": False, "msg": f"账号状态 {u['status']}，无法登录"}
    if not check_password(password, u["salt"], u["password_hash"]):
        return {"ok": False, "msg": "用户名或密码错误"}

    return issue_session(db, u["username"], ip, ua)


def login_oauth(db: DB, provider: str, provider_uid: str,
                profile: dict = None, ip: str = "", ua: str = "") -> dict:
    """第三方登录：已绑定→登录；未绑定→建申请等审核。"""
    b = db.one("""SELECT * FROM identity_bindings
                  WHERE provider=? AND provider_uid=?""", (provider, provider_uid))
    if b:
        db.ex("UPDATE identity_bindings SET last_login_at=? WHERE id=?",
              (now_iso(), b["id"]))
        return issue_session(db, b["username"], ip, ua)

    profile = profile or {}
    org = db.one("SELECT * FROM organizations WHERE code='tencent_cloud_dev_community'")
    r = create_request(
        db, org_id=org["id"],
        display_name=profile.get("name", ""),
        email=profile.get("email", ""), phone=profile.get("phone", ""),
        company=profile.get("company", ""),
        source="oauth", provider=provider, provider_uid=provider_uid,
        ip=ip, user_agent=ua)
    if not r["ok"]:
        return {"ok": False, "msg": r["msg"]}
    return {"ok": False, "need_review": True, "msg": "首次登录，已提交注册申请等待审核",
            "ticket": r["ticket"], "username": r["username"]}


def issue_session(db: DB, username: str, ip="", ua="", guest=False) -> dict:
    token = secrets.token_urlsafe(32)
    exp = (datetime.now(CST) + timedelta(hours=12)).strftime("%Y-%m-%d %H:%M:%S")
    org = db.one("""SELECT o.id FROM organizations o
                    JOIN user_org_roles r ON r.org_id=o.id
                    WHERE r.username=? AND r.status='active' LIMIT 1""", (username,))
    db.ex("""INSERT INTO sessions(token,username,org_id,is_guest,ip,user_agent,
            created_at,expires_at) VALUES(?,?,?,?,?,?,?,?)""",
          (token, username, org["id"] if org else None, 1 if guest else 0,
           ip, ua, now_iso(), exp))
    if not guest:
        db.ex("UPDATE users SET last_login_at=?, login_count=login_count+1"
              " WHERE username=?", (now_iso(), username))
        db.audit(username, "login", ip=ip)
    return {"ok": True, "token": token, "expires_at": exp,
            "username": username, "whoami": whoami(db, token)}


def guest_session(db: DB, ip="", ua="") -> dict:
    return issue_session(db, None, ip, ua, guest=True)


def whoami(db: DB, token: str) -> dict:
    s = db.one("SELECT * FROM sessions WHERE token=?", (token,))
    if not s:
        return {"ok": False, "msg": "会话不存在"}
    if s["revoked_at"] or s["expires_at"] < now_iso():
        return {"ok": False, "msg": "会话已过期"}

    if s["is_guest"]:
        return {"ok": True, "guest": True, "perms": {"can_view": 1}}

    u = db.one("SELECT * FROM users WHERE username=?", (s["username"],))
    roles = db.q("""SELECT r.code,r.name,r.level,r.org_id,o.code AS org_code,
                           u.valid_until
                    FROM user_org_roles u
                    JOIN org_roles r ON r.id=u.role_id
                    JOIN organizations o ON o.id=u.org_id
                    WHERE u.username=? AND u.status='active'
                      AND (u.valid_until IS NULL OR u.valid_until > ?)""",
                 (s["username"], now_iso()))
    perms = {}
    best_level = 999
    for r in roles:
        best_level = min(best_level, r["level"])
        dr = db.one("SELECT default_perms FROM org_roles WHERE code=? AND org_id=?",
                    (r["code"], r["org_id"]))
        if dr and dr["default_perms"]:
            for k, v in json.loads(dr["default_perms"]).items():
                perms[k] = max(perms.get(k, 0), int(v))

    return {"ok": True, "guest": False,
            "username": s["username"],
            "display_name": u["display_name"] if u else None,
            "is_admin": bool(u["is_admin"]) if u else False,
            "roles": [dict(r) for r in roles],
            "top_level": best_level if roles else 999,
            "perms": perms}


def logout(db: DB, token: str):
    db.ex("UPDATE sessions SET revoked_at=? WHERE token=?", (now_iso(), token))
    return {"ok": True}


# ────────────────────────────────────────────────────────────
# 管理操作
# ────────────────────────────────────────────────────────────

def admin_create_user(db: DB, org_id: int, *, username, password,
                      display_name="", phone="", email="", role_code="fde_student",
                      company="", job_title="", operator="admin") -> dict:
    """管理员代注册：直接生效，跳过审核。"""
    if db.one("SELECT 1 FROM users WHERE username=?", (username,)):
        return {"ok": False, "msg": "用户名已存在"}
    role = db.one("SELECT id FROM org_roles WHERE org_id=? AND code=?",
                  (org_id, role_code))
    if not role:
        return {"ok": False, "msg": f"角色 {role_code} 不存在"}
    if len(password) < 8:
        return {"ok": False, "msg": "密码至少 8 位"}

    ph, salt = hash_password(password)
    db.ex("""INSERT INTO users(username,salt,password_hash,display_name,phone,email,
             company,job_title,primary_org_id,status,created_at)
             VALUES(?,?,?,?,?,?,?,?,?,'active',?)""",
          (username, salt, ph, display_name, norm_phone(phone), norm_email(email),
           company, job_title, org_id, now_iso()))
    db.ex("""INSERT INTO user_org_roles(username,org_id,role_id,status,granted_by,granted_at)
             VALUES(?,?,?,'active',?,?)""",
          (username, org_id, role["id"], operator, now_iso()))
    db.audit(operator, "admin_create_user", target=username,
             detail={"role": role_code}, org_id=org_id)
    return {"ok": True, "username": username}


def set_member_role(db: DB, org_id: int, username: str, role_code: str,
                    valid_until: str = None, operator="admin") -> dict:
    role = db.one("SELECT id FROM org_roles WHERE org_id=? AND code=?",
                  (org_id, role_code))
    if not role:
        return {"ok": False, "msg": f"角色 {role_code} 不存在"}
    db.ex("""INSERT INTO user_org_roles
             (username,org_id,role_id,status,valid_until,granted_by,granted_at)
             VALUES(?,?,?,'active',?,?,?)
             ON CONFLICT(username,org_id,role_id)
             DO UPDATE SET status='active',valid_until=excluded.valid_until""",
          (username, org_id, role["id"], valid_until, operator, now_iso()))
    db.audit(operator, "set_role", target=username,
             detail={"role": role_code, "until": valid_until}, org_id=org_id)
    return {"ok": True}


def create_invite(db: DB, org_id: int, *, role_code: str, max_uses: int = 0,
                  days: int = 7, note: str = "", operator="admin") -> dict:
    role = db.one("SELECT id FROM org_roles WHERE org_id=? AND code=?",
                  (org_id, role_code))
    if not role:
        return {"ok": False, "msg": f"角色 {role_code} 不存在"}
    code = "INV-" + "".join(secrets.choice(string.ascii_uppercase + string.digits)
                            for _ in range(8))
    db.ex("""INSERT INTO invite_codes(org_id,code,role_id,max_uses,used_count,
             expires_at,status,created_by,created_at,note)
             VALUES(?,?,?,?,0,?, 'active',?,?,?)""",
          (org_id, code, role["id"], max_uses, add_days(days),
           operator, now_iso(), note))
    db.audit(operator, "create_invite", target=code,
             detail={"role": role_code, "uses": max_uses, "days": days}, org_id=org_id)
    return {"ok": True, "code": code, "role": role_code,
            "expires_at": add_days(days), "max_uses": max_uses}


# ────────────────────────────────────────────────────────────
# CLI
# ────────────────────────────────────────────────────────────

def default_db():
    env = os.environ.get("ORG_AUTH_DB")
    if env:
        return env
    return str(Path(__file__).parent / "data" / "org_auth.sqlite3")


def cmd_invite(args):
    db = DB(args.db)
    org = db.one("SELECT id FROM organizations WHERE code=?",
                 (args.org or "tencent_cloud_dev_community",))
    r = create_invite(db, org["id"], role_code=args.role,
                      max_uses=args.uses, days=args.days, note=args.note or "")
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0 if r["ok"] else 1


def cmd_pending(args):
    db = DB(args.db)
    org = db.one("SELECT id FROM organizations WHERE code=?",
                 (args.org or "tencent_cloud_dev_community",))
    rows = db.q("""SELECT r.id,r.ticket,r.username,r.display_name,r.phone,r.email,
                          r.company,r.source,r.provider,r.provider_uid,
                          r.submitted_at,ro.name AS role_name
                   FROM registration_requests r
                   LEFT JOIN org_roles ro ON ro.id=r.requested_role_id
                   WHERE r.org_id=? AND r.status='pending'
                   ORDER BY r.submitted_at DESC""", (org["id"],))
    if not rows:
        print("  无待审申请")
        return 0
    print(f"  待审 {len(rows)} 条：\n")
    for r in rows:
        st = review_status(db, r["id"])
        print(f"  [{r['ticket']}] {r['username']}  "
              f"{r['display_name'] or ''}  {r['company'] or ''}")
        print(f"      角色 {r['role_name']} ｜ 来源 {r['source']}"
              f"{'/' + r['provider'] if r['provider'] else ''}")
        print(f"      进度 {st['done']}/{st['need']}  还差：{'、'.join(st['remaining']) or '无'}")
        print()
    return 0


def cmd_members(args):
    db = DB(args.db)
    org = db.one("SELECT id FROM organizations WHERE code=?",
                 (args.org or "tencent_cloud_dev_community",))
    # 用组织角色关系取人（而不是 primary_org_id），
    # 否则审核人这类「先有账号后被授予组织角色」的人会被漏掉
    rows = db.q("""SELECT u.username,u.display_name,u.phone,u.email,u.company,
                          u.status,u.last_login_at,u.primary_org_id,
                          GROUP_CONCAT(r.name,'/') AS roles
                   FROM users u
                   JOIN user_org_roles ur ON ur.username=u.username
                        AND ur.org_id=? AND ur.status='active'
                   LEFT JOIN org_roles r ON r.id=ur.role_id
                   GROUP BY u.username ORDER BY r.level, u.created_at""",
                (org["id"],))
    print(f"  成员 {len(rows)} 人：\n")
    print(f"  {'用户名':20}{'姓名':12}{'角色':24}{'状态':10}最后登录")
    print(f"  {'─'*20}{'─'*12}{'─'*24}{'─'*10}{'─'*19}")
    for r in rows:
        print(f"  {r['username']:20}{(r['display_name'] or '-'):12}"
              f"{(r['roles'] or '-'):24}{r['status']:10}{r['last_login_at'] or '-'}")
    return 0


def cmd_doctor(args):
    """体检：会签人是否合法、审核人是否在组织内、有无卡死的申请。

    --live-db 指定线上业务库（growth_ops.sqlite3），用来交叉核对
    「审核人这个 username 在线上是否真的存在」。不传则跳过该项。
    """
    db = DB(args.db)
    org = db.one("SELECT * FROM organizations WHERE code=?",
                 (args.org or "tencent_cloud_dev_community",))
    if not org:
        print("✗ 组织不存在，先跑 init")
        return 1
    oid = org["id"]
    print(f"组织：{org['name']}  review_mode={org['review_mode']}\n")

    # 线上账号集合（可选）
    live_names = None
    live_db = getattr(args, "live_db", None)
    if live_db:
        try:
            lc = sqlite3.connect(f"file:{live_db}?mode=ro", uri=True)
            live_names = {r[0] for r in lc.execute("SELECT username FROM users")}
            lc.close()
            print(f"（已连线上库核对，存量账号 {len(live_names)} 个）\n")
        except Exception as e:
            print(f"（线上库读取失败，跳过核对：{e}）\n")

    ok = True
    rvs = get_reviewers(db, oid)
    print(f"[1] 审核人 {len(rvs)} 个")
    for r in rvs:
        in_org = db.one("""SELECT 1 FROM user_org_roles ur
                           JOIN org_roles ro ON ro.id=ur.role_id
                           WHERE ur.username=? AND ur.org_id=? AND ur.status='active'
                             AND ro.code=?""",
                        (r["username"], oid, REVIEWER_ORG_ROLE))
        flags = []
        if live_names is not None and r["username"] not in live_names:
            flags.append("线上无此账号")
            ok = False
        if not in_org:
            flags.append(f"不是本组织 {REVIEWER_ORG_ROLE}")
            ok = False
        print(f"    {r['username']:14}{r['label']:12}"
              f"{'✓ 线上存在 + 已入组织' if not flags else '✗ ' + '；'.join(flags)}")

    good, msgs = check_reviewer_distinct(db, oid)
    print(f"\n[2] 会签可行性：{'✓ 通过' if good else '✗ 不通过'}")
    for m in msgs:
        print(f"    · {m}")
        ok = False

    stuck = db.q("""SELECT id,ticket,username FROM registration_requests
                    WHERE org_id=? AND status='pending'""", (oid,))
    print(f"\n[3] 待审申请 {len(stuck)} 条")
    for s in stuck:
        st = review_status(db, s["id"])
        print(f"    [{s['ticket']}] {s['username']}  {st['done']}/{st['need']}"
              f"  还差：{'、'.join(st['remaining']) or '无'}")

    print(f"\n结论：{'✓ 可以上线' if ok else '✗ 有阻断项，修完再上线'}")
    return 0 if ok else 1


def main():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:
            pass

    ap = argparse.ArgumentParser(prog="org_auth", description="小仁同学多租户账号中心")
    ap.add_argument("--db", default=default_db())
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init", help="初始化库/组织/角色")
    p.add_argument("--schema")
    p.add_argument("--reviewers", help="审核人，格式 user1:标签1,user2:标签2")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("invite", help="生成邀请码")
    p.add_argument("--org")
    p.add_argument("--role", default="fde_student")
    p.add_argument("--uses", type=int, default=0)
    p.add_argument("--days", type=int, default=7)
    p.add_argument("--note")
    p.set_defaults(func=cmd_invite)

    p = sub.add_parser("pending", help="看待审")
    p.add_argument("--org")
    p.set_defaults(func=cmd_pending)

    p = sub.add_parser("members", help="看成员")
    p.add_argument("--org")
    p.set_defaults(func=cmd_members)

    p = sub.add_parser("doctor", help="体检：会签人/组织角色/卡死申请")
    p.add_argument("--org")
    p.add_argument("--live-db", help="线上业务库路径，用于核对审核人账号是否真实存在")
    p.set_defaults(func=cmd_doctor)

    a = ap.parse_args()
    sys.exit(a.func(a))


if __name__ == "__main__":
    main()
