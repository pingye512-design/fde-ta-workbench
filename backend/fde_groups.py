# -*- coding: utf-8 -*-
"""分组与建组：场次全局唯一、同场同组唯一、抢组提醒与官方排组。

设计要点
- 场次不重复建：建组时按「日期+场地」匹配已有场次，命中就复用同一个 event_id。
- 同场同组唯一：一个场次里第 N 组只能存在一条有效记录；重复创建直接 409 并提醒先建组的人。
- 抢组提醒：先建组的人收到可爱提醒「紧急情报！有人要抢占N组…」，可回答 是/否；
  回答「否」再问是否修改组号；确实不知道组号的，允许先建群（组号待排），由官方补排。
"""
import hashlib
import re
import time

CLASS_TYPE_LABEL = {"agile": "敏捷班", "deep": "深度班"}
GROUP_STATUS_LABEL = {
    "active": "已生效",
    "pending": "组号待排",
    "disputed": "待确认",
    "vacated": "已撤销",
}
_CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _F():
    import fde_web_submit as F
    return F


def _sid(prefix, seed):
    return prefix + hashlib.sha1(("%s|%s" % (seed, time.time_ns())).encode("utf-8")).hexdigest()[:10].upper()


# ---------------------------------------------------------------------------
# 班种：1 天=敏捷班，2 天及以上=深度班
# ---------------------------------------------------------------------------

def norm_days(value):
    """把 1 / "1" / "1天" / "两天" 统一成整数天数。"""
    s = str(value or "").strip()
    if not s:
        return None
    m = re.search(r"\d{1,2}", s)
    if m:
        n = int(m.group())
        return n if 0 < n <= 30 else None
    m = re.search(r"[一二三四五六七八九十]{1,2}", s)
    if m:
        t = m.group()
        if len(t) == 1:
            return _CN_NUM.get(t)
        if t[0] == "十":
            return 10 + _CN_NUM.get(t[1], 0)
        if t[1] == "十":
            return _CN_NUM.get(t[0], 0) * 10
        return _CN_NUM.get(t[0])
    return None


def detect_days(text):
    """从海报/通知文字里判断授课天数：先看「1 天/2 天/两天」这类显式写法。"""
    clean = re.sub(r"[ \t]+", " ", str(text or ""))
    for pat in (r"(?:授课|课程|时长|班期|学制|培训|天数)[^0-9一二三四五六七八九十\n]{0,8}([0-9]{1,2}|[一二三四五六七八九十]{1,2})\s*天",
                r"([0-9]{1,2}|[一二三四五六七八九十]{1,2})\s*天\s*(?:班|课程|授课|训练营|集训)?",
                r"[Dd]ay\s*([0-9]{1,2})",
                r"第\s*([0-9一二三四五六七八九十]{1,2})\s*天"):
        hits = [norm_days(m.group(1)) for m in re.finditer(pat, clean)]
        hits = [h for h in hits if h]
        if hits:
            return max(hits)
    return None


def class_type_of(event):
    """返回 {days, class_type, class_label, class_source}；显式字段优先，其次按天数推断。"""
    event = event or {}
    explicit = str(event.get("class_type") or "").strip().lower()
    days = norm_days(event.get("days"))
    if explicit not in CLASS_TYPE_LABEL:
        explicit = ""
    if not days and explicit:
        days = 1 if explicit == "agile" else 2
    if not explicit and days:
        explicit = "agile" if days == 1 else ("deep" if days >= 2 else "")
    source = "field" if (event.get("class_type") or event.get("days")) else ""
    if not source:
        guessed = detect_days(" ".join(str(event.get(k) or "") for k in ("title", "topic", "raw_text")))
        if guessed:
            days = guessed
            explicit = "agile" if guessed == 1 else "deep"
            source = "text"
    if not explicit:
        # 单日时段（同一天 09:30-18:00 这类）按 1 天处理，只做展示推断，不写库
        tm = str(event.get("time") or "").strip()
        if re.match(r"^\d{1,2}[:：]\d{2}\s*[-—~～]\s*\d{1,2}[:：]\d{2}$", tm):
            days, explicit, source = 1, "agile", "time"
    return {"days": days, "class_type": explicit,
            "class_label": CLASS_TYPE_LABEL.get(explicit, "待定"), "class_source": source}


def enrich_events(state):
    for ev in state.get("events", []):
        info = class_type_of(ev)
        ev["class_type"] = info["class_type"]
        ev["class_label"] = info["class_label"]
        ev["class_source"] = info["class_source"]
        if info["days"]:
            ev["days"] = info["days"]


# ---------------------------------------------------------------------------
# 组号
# ---------------------------------------------------------------------------

def norm_group_no(value):
    """"1" / "1组" / "第1组" / "第一组" / "一" → 1。"""
    s = str(value or "").strip()
    if not s:
        return None
    m = re.search(r"\d{1,3}", s)
    if m:
        n = int(m.group())
        return n if 0 < n <= 999 else None
    m = re.search(r"[一二三四五六七八九十]{1,2}", s)
    if m:
        return norm_days(m.group())
    return None


def group_label(no):
    return "第%d组" % no if no else "组号待排"


def _active(row):
    return str(row.get("status") or "active") in ("active", "pending", "disputed")


def active_groups(state, eid=None):
    rows = state.get("groups") or []
    return [g for g in rows if _active(g) and (not eid or g.get("event_id") == eid)]


def _find_group(state, gid):
    return next((g for g in (state.get("groups") or []) if g.get("id") == gid), None)


def _event_label(ev):
    return " ".join(str((ev or {}).get(k) or "").strip() for k in ("date", "city", "title")).strip()


def _groups_with_label(state):
    events = {e.get("id"): e for e in state.get("events", [])}
    counts = {}
    for eid, rows in (state.get("rosters") or {}).items():
        for r in rows or []:
            if str(r.get("status") or "") == "removed":
                continue
            no = norm_group_no(r.get("group"))
            if no:
                counts[(eid, no)] = counts.get((eid, no), 0) + 1
    out = []
    for g in state.get("groups") or []:
        ev = events.get(g.get("event_id")) or {}
        item = dict(g)
        item["event_label"] = _event_label(ev)
        item["event_date"] = ev.get("date", "")
        item["status_label"] = GROUP_STATUS_LABEL.get(str(g.get("status") or "active"), "")
        item["student_count"] = counts.get((g.get("event_id"), g.get("group_no")), 0)
        out.append(item)
    out.sort(key=lambda x: (str(x.get("event_date") or ""), -(x.get("group_no") or 999)), reverse=False)
    return out


def _push_ping(state, to, to_name, kind, text, event_id="", group_id="", group_no=None,
               options=None, extra=None, from_name=""):
    ping = {
        "id": _sid("PING-", "%s|%s" % (to, text[:20])),
        "kind": kind,
        "to": to,
        "to_name": to_name or to,
        "text": text,
        "event_id": event_id,
        "group_id": group_id,
        "group_no": group_no,
        "options": options or [],
        "extra": extra or {},
        "from_name": from_name,
        "status": "open",
        "created_at": _F()._now(),
        "answer": "",
        "answer_at": "",
    }
    state.setdefault("group_pings", []).append(ping)
    state["group_pings"] = state["group_pings"][-400:]
    return ping


def _user_of(state, username):
    a = (state.get("assignments") or {}).get(username) or {}
    return a.get("display_name") or username


def _pings_for(state, username, manager):
    rows = [p for p in (state.get("group_pings") or []) if p.get("status") == "open"]
    if not manager:
        rows = [p for p in rows if p.get("to") == username]
    return list(reversed(rows))[:60]


# ---------------------------------------------------------------------------
# 接口
# ---------------------------------------------------------------------------

def handle_get_groups(handler, path):
    F = _F()
    user = F._require_org_user(handler)
    if not user:
        return
    state = F._load_state()
    if not F._has_classroom_access(user, state):
        return F._error(handler, "当前账号未获 FDE 课堂工作台授权", 403)
    enrich_events(state)
    username = str(user.get("username") or "")
    manager = F._is_manager(user, state)
    events = []
    for ev in sorted(state.get("events", []), key=lambda e: str(e.get("date") or ""), reverse=True):
        events.append({
            "id": ev.get("id"), "date": ev.get("date", ""), "time": ev.get("time", ""),
            "city": ev.get("city", ""), "title": ev.get("title", ""),
            "days": ev.get("days"), "class_type": ev.get("class_type", ""),
            "class_label": ev.get("class_label", "待定"), "class_source": ev.get("class_source", ""),
            "group_count": ev.get("group_count", ""),
            "label": _event_label(ev),
        })
    groups = _groups_with_label(state)
    if not manager:
        mine = {g.get("event_id") for g in groups if g.get("assistant_username") == username or g.get("created_by") == username}
        groups = [g for g in groups if g.get("event_id") in mine] if mine else groups
    F._json(handler, {
        "ok": True,
        "me": {"username": username, "display_name": user.get("display_name") or username, "manager": manager},
        "events": events,
        "groups": groups,
        "pings": _pings_for(state, username, manager),
        "now": F._now(),
    })


def handle_post_group_create(handler, path):
    """建组：同一场次同一个组只能有一条；被别人占了就提醒先建组的人。"""
    F = _F()
    user = F._require_org_user(handler)
    if not user:
        return
    state = F._load_state()
    if not F._has_classroom_access(user, state):
        return F._error(handler, "当前账号未获 FDE 课堂工作台授权", 403)
    body = F._read_json_body(handler) or {}
    username = str(user.get("username") or "")
    display = user.get("display_name") or username

    event = None
    matched_by = ""
    eid = str(body.get("event_id") or "").strip()
    if eid:
        event = next((e for e in state.get("events", []) if e.get("id") == eid), None)
        if event is not None:
            matched_by = "event_id"
    if event is None:
        date_text = str(body.get("date") or "").strip()
        if date_text:
            event = F._match_event(state, date_text, str(body.get("address") or ""),
                                   str(body.get("city") or ""), str(body.get("title") or ""))
            if event is not None:
                matched_by = "date+place"
    if event is None:
        return F._json(handler, {
            "ok": False, "code": "no_event",
            "msg": "没有找到这一场：同一日期+场地只会存在一个场次，请先在场次里选好，或让管理员先建这一场",
        }, 404)
    reused = matched_by == "date+place"

    unknown = bool(body.get("unknown"))
    no = None if unknown else norm_group_no(body.get("group_no"))
    assistant_name = str(body.get("assistant_name") or "").strip() or display
    chat_name = str(body.get("chat_name") or "").strip()
    chat_res = str(body.get("chat_resource_id") or "").strip()
    note = str(body.get("note") or "").strip()
    if not unknown and no is None:
        return F._error(handler, "请填写你的组号；实在不确定就勾选「我不知道自己是几组」，先建群、组名后补")

    # 同场同组唯一
    if no:
        taken = next((g for g in active_groups(state, event["id"]) if g.get("group_no") == no), None)
        if taken:
            target = str(taken.get("created_by") or taken.get("assistant_username") or "")
            ping = None
            if target and target != username:
                ping = _push_ping(
                    state, target, taken.get("assistant_name") or target, "claim",
                    "紧急情报！有人要抢占%d组，请确认我们正确的营地序列是否 %d" % (no, no),
                    event_id=event["id"], group_id=taken.get("id"), group_no=no,
                    options=["是", "否"], from_name=display,
                    extra={"challenger": username, "challenger_name": display,
                           "challenger_chat": chat_name, "challenger_note": note},
                )
            F._audit(state, user, "建组冲突（同场同组已存在）", taken.get("id"), None,
                     {"event_id": event["id"], "group_no": no, "challenger": username},
                     "重复建 %d 组" % no)
            F._save_state(state)
            return F._json(handler, {
                "ok": False, "code": "group_taken",
                "msg": "%d组已创建，请确认你的带组信息是否有误" % no,
                "existing": {"group_id": taken.get("id"), "group_no": no,
                             "assistant": taken.get("assistant_name"),
                             "chat_name": taken.get("chat_name"),
                             "created_at": taken.get("created_at")},
                "notified": bool(ping), "ping_id": (ping or {}).get("id", ""),
                "hint": ("已提醒先建组的 %s 确认营地序列" % (taken.get("assistant_name") or target)) if ping else
                        "这一组是你自己建的，无需重复创建",
            }, 409)

    group = {
        "id": _sid("GRP-", "%s|%s|%s" % (event["id"], no, username)),
        "event_id": event["id"],
        "group_no": no,
        "group_label": group_label(no),
        "assistant_name": assistant_name,
        "assistant_username": username,
        "chat_name": chat_name,
        "chat_resource_id": chat_res,
        "status": "active" if no else "pending",
        "note": note,
        "created_by": username,
        "created_by_name": display,
        "created_at": F._now(),
        "updated_at": F._now(),
    }
    state.setdefault("groups", []).append(group)
    F._audit(state, user, "建组" if no else "建组（组号待排，先建群）", group["id"], None, group,
             note or ("第%d组" % no if no else "报名表姓名：%s" % assistant_name))
    F._save_state(state)
    F._json(handler, {
        "ok": True,
        "group": group,
        "event": {"id": event["id"], "label": _event_label(event)},
        "event_reused": reused,
        "msg": ("已登记 %s（%s）" % (group_label(no), _event_label(event))) if no else
               "已先建群，组号待排：管理员或官方人员会按报名表给你排正确的组名",
    })


def handle_post_group_answer(handler, path):
    """回答抢组提醒：是 / 否；答否后再问是否修改组号。"""
    F = _F()
    user = F._require_org_user(handler)
    if not user:
        return
    state = F._load_state()
    if not F._has_classroom_access(user, state):
        return F._error(handler, "当前账号未获 FDE 课堂工作台授权", 403)
    body = F._read_json_body(handler) or {}
    username = str(user.get("username") or "")
    manager = F._is_manager(user, state)
    ping = next((p for p in (state.get("group_pings") or []) if p.get("id") == str(body.get("ping_id") or "")), None)
    if ping is None:
        return F._error(handler, "这条提醒不存在", 404)
    if ping.get("status") != "open":
        return F._error(handler, "这条提醒已经处理过了")
    if ping.get("to") != username and not manager:
        return F._error(handler, "这条提醒不是发给你的", 403)
    answer = str(body.get("answer") or "").strip().lower()
    if answer not in ("yes", "no", "change", "keep"):
        return F._error(handler, "请选择 是 / 否，或 修改 / 保持")
    event_id = ping.get("event_id") or ""
    group = _find_group(state, ping.get("group_id") or "")
    extra = ping.get("extra") or {}
    challenger = str(extra.get("challenger") or "")
    challenger_name = str(extra.get("challenger_name") or challenger)
    mine_name = ping.get("to_name") or _user_of(state, ping.get("to") or "")

    def done(text=""):
        ping["status"] = "done"
        ping["answer"] = answer
        ping["answer_at"] = F._now()
        if text:
            ping["result_text"] = text

    if answer == "yes":
        done("已确认：%s" % group_label(ping.get("group_no")))
        if challenger and challenger != username:
            _push_ping(state, challenger, challenger_name, "denied",
                       "%s组确认是 %s 的，请你换一个组号；不确定就勾「我不知道自己是几组」，先建群也行" %
                       (ping.get("group_no") or "", mine_name),
                       event_id=event_id, group_id=ping.get("group_id"), group_no=ping.get("group_no"),
                       options=["知道了"], from_name=mine_name)
        F._audit(state, user, "确认组号归属（是）", ping.get("group_id") or "", None,
               {"group_no": ping.get("group_no"), "challenger": challenger}, "回答抢组提醒")
        F._save_state(state)
        return F._json(handler, {"ok": True, "msg": "已确认：%s 是你的" % group_label(ping.get("group_no")),
                                 "notified": bool(challenger)})

    if answer == "no":
        done("否认归属，转入修改")
        if group:
            group["status"] = "disputed"
            group["updated_at"] = F._now()
        _push_ping(state, ping.get("to"), mine_name, "ask_change",
                   "收到～那%s应该不是你的。要不要现在改成正确的组号？不知道就选「先建群、组名后补」" %
                   group_label(ping.get("group_no")),
                   event_id=event_id, group_id=ping.get("group_id"), group_no=ping.get("group_no"),
                   options=["修改", "保持"], from_name=challenger_name or "系统",
                   extra={"challenger": challenger, "challenger_name": challenger_name})
        F._audit(state, user, "否认组号归属（否）", ping.get("group_id") or "", None,
               {"group_no": ping.get("group_no")}, "回答抢组提醒，已追问是否修改")
        F._save_state(state)
        return F._json(handler, {"ok": True, "code": "ask_change",
                                 "msg": "已记录：%s 不是你的。是否要现在修改组号？" % group_label(ping.get("group_no"))})

    if answer == "change":
        new_no = norm_group_no(body.get("new_group_no"))
        if new_no is None:
            return F._error(handler, "请填写要改成的组号（数字），或者点「保持」")
        if group is None:
            return F._error(handler, "这条提醒对应的组已经不存在", 404)
        clash = next((g for g in active_groups(state, group.get("event_id"))
                      if g.get("group_no") == new_no and g.get("id") != group.get("id")), None)
        if clash:
            return F._json(handler, {
                "ok": False, "code": "group_taken",
                "msg": "%d组已创建，请确认你的带组信息是否有误" % new_no,
                "existing": {"group_no": new_no, "assistant": clash.get("assistant_name")},
            }, 409)
        before = dict(group)
        group["group_no"] = new_no
        group["group_label"] = group_label(new_no)
        group["status"] = "active"
        group["updated_at"] = F._now()
        done("已改到 %s" % group_label(new_no))
        if challenger and challenger != username:
            _push_ping(state, challenger, challenger_name, "freed",
                       "%s已改到 %s，原来的 %s 空出来了，你可以重新建" %
                       (mine_name, group_label(new_no), group_label(norm_group_no(before.get("group_no")))),
                       event_id=event_id, group_id=group.get("id"), group_no=new_no,
                       options=["知道了"], from_name=mine_name)
        F._audit(state, user, "修改自己的组号", group.get("id"), before, group, str(body.get("reason") or "抢组提醒后修改"))
        F._save_state(state)
        return F._json(handler, {"ok": True, "group": group, "msg": "已改为 %s" % group_label(new_no)})

    # keep：确认保持当前组号
    done("保持 %s" % group_label(ping.get("group_no")))
    if group and group.get("status") == "disputed":
        group["status"] = "active"
        group["updated_at"] = F._now()
    if challenger and challenger != username:
        _push_ping(state, challenger, challenger_name, "denied",
                   "%s组仍然是 %s 的，请你换一个组号；不确定就勾「我不知道自己是几组」，先建群也行" %
                   (ping.get("group_no") or "", mine_name),
                   event_id=event_id, group_id=ping.get("group_id"), group_no=ping.get("group_no"),
                   options=["知道了"], from_name=mine_name)
    F._audit(state, user, "保持自己的组号", ping.get("group_id") or "", None,
           {"group_no": ping.get("group_no")}, "抢组提醒后保持")
    F._save_state(state)
    F._json(handler, {"ok": True, "msg": "已保持 %s" % group_label(ping.get("group_no"))})


def handle_post_group_assign(handler, path):
    """管理员/官方排组：给「组号待排」的群补上正确组号，或纠正组号。"""
    F = _F()
    user = F._require_org_user(handler)
    if not user:
        return
    state = F._load_state()
    if not F._has_classroom_access(user, state):
        return F._error(handler, "当前账号未获 FDE 课堂工作台授权", 403)
    body = F._read_json_body(handler) or {}
    group = _find_group(state, str(body.get("group_id") or ""))
    if group is None:
        return F._error(handler, "没有这条组记录", 404)
    username = str(user.get("username") or "")
    manager = F._is_manager(user, state)
    if not manager and group.get("assistant_username") != username and group.get("created_by") != username:
        return F._error(handler, "只有管理员/官方或本人可以改这个组的组号", 403)
    new_no = norm_group_no(body.get("group_no"))
    if new_no is None:
        return F._error(handler, "请填写正确的组号（数字）")
    clash = next((g for g in active_groups(state, group.get("event_id"))
                  if g.get("group_no") == new_no and g.get("id") != group.get("id")), None)
    if clash:
        return F._json(handler, {
            "ok": False, "code": "group_taken",
            "msg": "%d组已创建，请确认你的带组信息是否有误" % new_no,
            "existing": {"group_no": new_no, "assistant": clash.get("assistant_name")},
        }, 409)
    before = dict(group)
    group["group_no"] = new_no
    group["group_label"] = group_label(new_no)
    if str(group.get("status") or "") in ("pending", "disputed"):
        group["status"] = "active"
    group["assigned_by"] = username
    group["assigned_at"] = F._now()
    group["updated_at"] = F._now()
    F._audit(state, user, "官方排组", group.get("id"), before, group, str(body.get("reason") or "按报名表排组"))
    F._save_state(state)
    F._json(handler, {"ok": True, "group": group, "msg": "已排为 %s" % group_label(new_no)})


def handle_post_group_delete(handler, path):
    """撤销一条组记录：组号随之释放，其他人可以重新建。"""
    F = _F()
    user = F._require_org_user(handler)
    if not user:
        return
    state = F._load_state()
    if not F._has_classroom_access(user, state):
        return F._error(handler, "当前账号未获 FDE 课堂工作台授权", 403)
    body = F._read_json_body(handler) or {}
    group = _find_group(state, str(body.get("group_id") or ""))
    if group is None:
        return F._error(handler, "没有这条组记录", 404)
    username = str(user.get("username") or "")
    if not F._is_manager(user, state) and group.get("created_by") != username:
        return F._error(handler, "只能撤销自己建的组", 403)
    before = dict(group)
    group["status"] = "vacated"
    group["updated_at"] = F._now()
    group["vacated_by"] = username
    F._audit(state, user, "撤销建组", group.get("id"), before, group, str(body.get("reason") or "撤销"))
    F._save_state(state)
    F._json(handler, {"ok": True, "msg": "%s 已撤销，组号已释放" % group.get("group_label")})


def handle_post_event_class(handler, path):
    """设置场次班种：1 天=敏捷班，2 天=深度班。"""
    F = _F()
    user = F._require_manager(handler)
    if not user:
        return
    state = F._load_state()
    body = F._read_json_body(handler) or {}
    event = next((e for e in state.get("events", []) if e.get("id") == str(body.get("event_id") or "")), None)
    if event is None:
        return F._error(handler, "场次不存在", 404)
    before = {"days": event.get("days"), "class_type": event.get("class_type")}
    ctype = str(body.get("class_type") or "").strip().lower()
    days = norm_days(body.get("days"))
    if ctype in CLASS_TYPE_LABEL:
        days = 1 if ctype == "agile" else 2
    elif days:
        ctype = "agile" if days == 1 else "deep"
    if not days:
        return F._error(handler, "请选择天数（1 天=敏捷班，2 天及以上=深度班）")
    event["days"] = days
    event["class_type"] = ctype
    event["updated_at"] = F._now()
    F._audit(state, user, "设置班种", event.get("id"), before,
             {"days": days, "class_type": ctype}, str(body.get("reason") or "手动设置班种"))
    F._save_state(state)
    F._json(handler, {"ok": True, "event": {"id": event.get("id"), "days": days, "class_type": ctype,
                                            "class_label": CLASS_TYPE_LABEL.get(ctype, "待定")}})

