# -*- coding: utf-8 -*-
"""微信扫码免登录建组：助教/官方/场地扫码建组，学员只进组不建组。"""
import hashlib
import io
import random
import string
import time

SCAN_ROLES = {"assistant": "助教", "official": "官方老师", "site": "场地工作人员"}
SCAN_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _code():
    return "".join(random.choices(SCAN_CODE_ALPHABET, k=6))


def _now_iso(days=7):
    import datetime
    return (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=days)).isoformat(timespec="seconds")


def _norm_name(s):
    """姓名归一：全角转半角、去掉所有空白与常见标点，便于白名单比对。"""
    import unicodedata
    raw = unicodedata.normalize("NFKC", str(s or ""))
    return "".join(ch for ch in raw if not ch.isspace() and ch not in "·・.,，。、")


def _parse_names(raw):
    """把「张三，李四 王五」或数组解析成去重后的姓名列表。"""
    if isinstance(raw, (list, tuple)):
        parts = list(raw)
    else:
        text = str(raw or "").replace("\r", "\n")
        for ch in (",", "，", ";", "；", "、", "/", "|", "\t"):
            text = text.replace(ch, "\n")
        parts = text.split("\n")
    expanded = []
    for seg in parts:
        seg = str(seg or "").strip()
        if " " in seg or "\u3000" in seg:
            bits = [b for b in seg.replace("\u3000", " ").split(" ") if b]
            if len(bits) > 1 and all(2 <= len(b) <= 4 and all("\u4e00" <= c <= "\u9fff" for c in b) for b in bits):
                expanded.extend(bits)
                continue
        expanded.append(seg)
    parts = expanded
    out, seen = [], set()
    for p in parts:
        name = str(p or "").strip()[:24]
        key = _norm_name(name)
        if len(key) < 2 or key in seen:
            continue
        seen.add(key)
        out.append(name)
        if len(out) >= 50:
            break
    return out


def _revoked(t):
    return bool(t.get("revoked"))


def _allowed(t, name):
    names = t.get("names") or []
    if not names:
        return True
    key = _norm_name(name)
    for raw in names:
        other = _norm_name(raw)
        if key == other:
            return True
        if len(key) >= 2 and len(other) >= 2 and abs(len(key) - len(other)) <= 6:
            if key in other or other in key:
                return True
    return False


def _expired(t):
    import datetime
    raw = str(t.get("expires_at") or "")
    if not raw:
        return False
    try:
        exp = datetime.datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except Exception:
        return False
    return datetime.datetime.now(datetime.timezone.utc) > exp


def _ticket(state, code):
    code = str(code or "").strip().upper()
    return next((t for t in (state.get("scan_tickets") or []) if t.get("code") == code), None)


def handle_post_scan_ticket(handler, path):
    F = _FACADE()
    user = F._require_manager(handler)
    if not user:
        return
    state = F._load_state()
    body = F._read_json_body(handler) or {}
    role = str(body.get("role") or "assistant").strip().lower()
    if role not in SCAN_ROLES:
        return F._error(handler, "扫码身份只支持 助教 / 官方老师 / 场地工作人员")
    code = _code()
    for _ in range(20):
        if not _ticket(state, code):
            break
        code = _code()
    names = _parse_names(body.get("names"))
    item = {"code": code, "role": role, "role_label": SCAN_ROLES[role], "names": names,
            "note": str(body.get("note") or "")[:80], "created_by": user.get("username"),
            "created_by_name": user.get("display_name") or user.get("username"),
            "created_at": F._now(), "expires_at": _now_iso(14)}
    state.setdefault("scan_tickets", []).append(item)
    state["scan_tickets"] = state["scan_tickets"][-60:]
    F._audit(state, user, "生成扫码建组码", code, None, item, "微信扫码免登录建组")
    F._save_state(state)
    F._json(handler, {"ok": True, "ticket": item,
                      "url": F.QR_SITE + "/account/scan-group.html?c=" + code,
                      "qr": "/api/fde-submit/classroom/qr?target=scan&c=" + code + "&format=png"})


def handle_get_scan_tickets(handler, path):
    F = _FACADE()
    user = F._require_manager(handler)
    if not user:
        return
    state = F._load_state()
    rows = []
    for t in reversed(state.get("scan_tickets") or []):
        rows.append({"code": t.get("code"), "role": t.get("role"), "role_label": t.get("role_label"),
                     "created_at": t.get("created_at"), "expires_at": t.get("expires_at"),
                     "names": t.get("names") or [], "names_count": len(t.get("names") or []),
                     "revoked": _revoked(t),
                     "expired": _expired(t), "url": F.QR_SITE + "/account/scan-group.html?c=" + str(t.get("code"))})
    F._json(handler, {"ok": True, "tickets": rows[:20]})


def handle_post_scan_revoke(handler, path):
    """停用某个扫码码（白名单码泄漏时止损）。"""
    F = _FACADE()
    user = F._require_manager(handler)
    if not user:
        return
    state = F._load_state()
    body = F._read_json_body(handler) or {}
    code = str(body.get("code") or "").strip().upper()
    t = _ticket(state, code)
    if t is None:
        return F._error(handler, "这个码不存在", 404)
    t["revoked"] = True
    t["revoked_at"] = F._now()
    t["revoked_by"] = user.get("username")
    F._audit(state, user, "停用扫码建组码", code, None, None, "停用扫码码")
    F._save_state(state)
    F._json(handler, {"ok": True, "msg": "已停用 " + code})


def handle_get_scan_info(handler, path):
    """公开：扫码页要知道能选哪些场次、哪些组已经被占。"""
    F = _FACADE()
    qs = F.up.parse_qs(F.up.urlparse(path).query)
    code = (qs.get("c") or [""])[0].strip().upper()
    state = F._load_state()
    t = _ticket(state, code)
    if not t:
        return F._json(handler, {"ok": False, "msg": "这个码无效，请向管理员或官方重新要一个"}, 404)
    if _expired(t):
        return F._json(handler, {"ok": False, "msg": "这个码已过期，请向管理员或官方重新要一个"}, 410)
    if _revoked(t):
        return F._json(handler, {"ok": False, "msg": "这个码已被停用，请向管理员或官方重新要一个"}, 403)
    events, taken = [], {}
    if _G is not None:
        _G.enrich_events(state)
    for ev in sorted(state.get("events", []), key=lambda e: str(e.get("date") or ""), reverse=True):
        label = " ".join(str(ev.get(k) or "").strip() for k in ("date", "city")).strip() or "未排期"
        events.append({"id": ev.get("id"), "label": label, "date": ev.get("date") or "",
                       "city": ev.get("city") or "", "class_label": ev.get("class_label") or "待定"})
        rows = []
        for g in (state.get("groups") or []):
            if g.get("event_id") != ev.get("id"):
                continue
            if str(g.get("status") or "") not in ("active", "pending", "disputed"):
                continue
            rows.append({"group_no": g.get("group_no"), "group_label": g.get("group_label"),
                         "assistant": g.get("assistant_name")})
        taken[ev.get("id")] = rows
    names = t.get("names") or []
    F._json(handler, {"ok": True, "role": t.get("role"), "role_label": t.get("role_label"),
                      "creator": t.get("created_by_name"), "expires_at": t.get("expires_at"),
                      "events": events, "taken": taken, "names": names,
                      "restricted": bool(names), "names_count": len(names),
                      "can_create": t.get("role") in SCAN_ROLES})


def handle_post_scan_create(handler, path):
    """公开：扫码的人自己建组；学员只进组不建组。"""
    F = _FACADE()
    body = F._read_json_body(handler) or {}
    code = str(body.get("code") or "").strip().upper()
    state = F._load_state()
    t = _ticket(state, code)
    if not t:
        return F._json(handler, {"ok": False, "msg": "这个码无效，请向管理员或官方重新要一个"}, 404)
    if _expired(t):
        return F._json(handler, {"ok": False, "msg": "这个码已过期，请向管理员或官方重新要一个"}, 410)
    if _revoked(t):
        return F._json(handler, {"ok": False, "msg": "这个码已被停用，请向管理员或官方重新要一个"}, 403)
    role = str(t.get("role") or "")
    if role not in SCAN_ROLES:
        return F._json(handler, {"ok": False, "msg": "这个码只能进组，不能建组"}, 403)
    eid = str(body.get("event_id") or "").strip()
    event = next((e for e in state.get("events", []) if e.get("id") == eid), None)
    if event is None:
        return F._error(handler, "请选择场次")
    name = str(body.get("assistant_name") or "").strip()
    if len(name) < 2:
        return F._error(handler, "请填写官方助教报名表上的姓名")
    names = t.get("names") or []
    if names and not _allowed(t, name):
        return F._json(handler, {
            "ok": False, "code": "name_not_allowed",
            "msg": "「%s」不在这个码的名单里，请填官方助教报名表上的姓名；姓名写错或还没进名单，就找管理员要一个新码" % name[:24],
            "names": names, "restricted": True}, 403)
    unknown = bool(body.get("unknown"))
    no = None if unknown else (_G.norm_group_no(body.get("group_no")) if _G is not None else None)
    if not unknown and no is None:
        return F._error(handler, "请填写组号；不确定就勾「我不知道自己是几组」")
    chat = str(body.get("chat_name") or "").strip()
    note = str(body.get("note") or "").strip()
    if _G is None:
        return F._error(handler, "分组模块未加载", 500)
    seat = hashlib.sha1((name + "|" + chat).encode("utf-8")).hexdigest()[:6]
    if names:
        mine = next((g for g in _G.active_groups(state, event["id"])
                     if _norm_name(g.get("assistant_name")) == _norm_name(name)), None)
        if mine:
            return F._json(handler, {
                "ok": False, "code": "already_created",
                "msg": "「%s」在这个场次已经建过 %s，要改组号或撤销请找管理员" % (name[:24], mine.get("group_label") or "一个组"),
                "existing": {"group_no": mine.get("group_no"), "group_label": mine.get("group_label"),
                             "assistant": mine.get("assistant_name"), "chat_name": mine.get("chat_name")}}, 409)
    actor = {"username": "scan:" + code + ":" + seat, "display_name": name}

    if no:
        taken = next((g for g in _G.active_groups(state, event["id"]) if g.get("group_no") == no), None)
        if taken:
            target = str(taken.get("created_by") or taken.get("assistant_username") or "")
            ping = None
            if target and target != actor["username"]:
                ping = _G._push_ping(
                    state, target, taken.get("assistant_name") or target, "claim",
                    "紧急情报！有人要抢占%d组，请确认我们正确的营地序列是否 %d" % (no, no),
                    event_id=event["id"], group_id=taken.get("id"), group_no=no,
                    options=["是", "否"], from_name=name + "（扫码）",
                    extra={"challenger": actor["username"], "challenger_name": name,
                           "challenger_chat": chat, "challenger_note": note},
                )
            state.setdefault("audit", []).append({
                "at": F._now(), "actor": actor["username"], "action": "扫码建组冲突",
                "target": taken.get("id"), "detail": {"event_id": event["id"], "group_no": no, "ip": F._client_ip(handler)}})
            F._save_state(state)
            return F._json(handler, {
                "ok": False, "code": "group_taken",
                "msg": "%d组已创建，请确认你的带组信息是否有误" % no,
                "existing": {"group_no": no, "assistant": taken.get("assistant_name"), "chat_name": taken.get("chat_name")},
                "notified": bool(ping)}, 409)

    gid = "GRP-" + hashlib.sha1(("%s|%s|%s" % (event["id"], no, name)).encode("utf-8")).hexdigest()[:10].upper()
    group = {"id": gid, "event_id": event["id"], "group_no": no,
             "group_label": _G.group_label(no), "assistant_name": name,
             "assistant_username": "", "chat_name": chat, "chat_resource_id": "",
             "status": "active" if no else "pending", "note": note,
             "created_by": actor["username"], "created_by_name": name + "（扫码·%s）" % t.get("role_label"),
             "via": "scan", "scan_code": code, "ip": F._client_ip(handler),
             "created_at": F._now(), "updated_at": F._now()}
    state.setdefault("groups", []).append(group)
    state.setdefault("audit", []).append({
        "at": F._now(), "actor": actor["username"], "action": "扫码建组", "target": gid,
        "detail": {"event_id": event["id"], "group_no": no, "name": name, "ip": F._client_ip(handler)}})
    F._save_state(state)
    F._json(handler, {"ok": True, "group": group,
                      "msg": ("已登记 %s" % _G.group_label(no)) if no else "已先建群，组号由管理员或官方后补"})


def _FACADE():
    import fde_web_submit as F
    return F


try:
    import fde_groups as _G
except Exception:
    _G = None

