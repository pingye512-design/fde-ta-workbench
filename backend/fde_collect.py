# -*- coding: utf-8 -*-
"""文件收集站：把学员/助教/老师交上来的文件按「场次 → 组」归档，官方一键打包下载。

文件来源
- 成果归档 ZIP（case_uploads，结构检测通过才收）
- 收发通道投递（resources，含免登录上传码 relay 交上来的文件）
"""
import io
import json
import re
import time
import zipfile

try:
    import fde_groups as _G
except Exception:
    _G = None


def _F():
    import fde_web_submit as F
    return F


def _label(ev):
    ev = ev or {}
    return " ".join(str(ev.get(k) or "").strip() for k in ("date", "city")).strip() or "未关联场次"


def _group_text(ev, raw):
    if _G is not None:
        no = _G.norm_group_no(raw)
        if no:
            return _G.group_label(no)
    s = str(raw or "").strip()
    return s or "未分组"


def collect_items(state):
    events = {e.get("id"): e for e in state.get("events", [])}
    assignments = state.get("assignments", {})

    def a_of(un):
        return assignments.get(un) or {}

    items = []
    for c in state.get("case_uploads", []):
        un = str(c.get("username") or "")
        a = a_of(un)
        eid = str(c.get("event_id") or a.get("event_id") or "")
        ev = events.get(eid) or {}
        items.append({
            "id": c.get("id"), "kind": "case", "source": "成果归档",
            "name": "%s.zip" % (c.get("id") or "case"),
            "title": "成果归档 ZIP（%d 个文件）" % int(c.get("files") or 0),
            "size": int(c.get("size") or 0), "at": c.get("at") or "",
            "by": un, "by_name": c.get("display_name") or un or "未署名",
            "event_id": eid, "event_label": _label(ev),
            "group": _group_text(ev, c.get("group") or a.get("group")),
            "files": int(c.get("files") or 0), "ip": c.get("ip") or "",
        })
    for r in state.get("resources", []):
        if str(r.get("category") or "") not in ("drop", "classroom", "group_share"):
            continue
        eid = str(r.get("event_id") or "")
        ev = events.get(eid) or {}
        raw_group = r.get("group") or ""
        if not raw_group and str(r.get("visibility") or "") == "group":
            raw_group = r.get("target") or ""
        by = str(r.get("issued_by") or "")
        items.append({
            "id": r.get("id"), "kind": "file", "source": "收发通道",
            "name": r.get("original_name") or r.get("title") or "文件",
            "title": r.get("title") or r.get("original_name") or "文件",
            "size": int(r.get("size") or 0), "at": r.get("issued_at") or "",
            "by": by, "by_name": r.get("issued_by_name") or by or "未署名",
            "event_id": eid, "event_label": _label(ev),
            "group": _group_text(ev, raw_group), "files": 1, "ip": r.get("ip") or "",
            "visibility": r.get("visibility") or "all",
        })
    items.sort(key=lambda x: str(x.get("at") or ""), reverse=True)
    return items


def _buckets(state, items):
    order = {}
    for ev in state.get("events", []):
        order[ev.get("id")] = str(ev.get("date") or "")
    groups = {}
    for it in items:
        key = "%s|%s" % (it.get("event_id") or "", it.get("group") or "")
        b = groups.get(key)
        if b is None:
            b = groups[key] = {"key": key, "event_id": it.get("event_id") or "",
                               "event_label": it.get("event_label"), "group": it.get("group"),
                               "items": [], "count": 0, "size": 0, "latest": "",
                               "students": set()}
        b["items"].append(it)
        b["count"] += int(it.get("files") or 1)
        b["size"] += int(it.get("size") or 0)
        if str(it.get("at") or "") > str(b["latest"] or ""):
            b["latest"] = it.get("at") or ""
        if it.get("by"):
            b["students"].add(it.get("by"))
    rows = list(groups.values())
    for b in rows:
        b["people"] = len(b["students"])
        b.pop("students", None)
    rows.sort(key=lambda b: (order.get(b["event_id"]) or "", b["group"]), reverse=True)
    return rows


def _visible(state, user, manager, items):
    if manager:
        return items
    me = str(user.get("username") or "")
    my_group = str((state.get("assignments", {}).get(me) or {}).get("group") or "")
    out = []
    for it in items:
        if it.get("by") == me or (my_group and it.get("group") == _group_text({}, my_group)):
            out.append(it)
    return out


def handle_get_collect(handler, path):
    F = _F()
    user = F._require_org_user(handler)
    if not user:
        return
    state = F._load_state()
    if not F._has_classroom_access(user, state):
        return F._error(handler, "当前账号未获 FDE 课堂工作台授权", 403)
    manager = F._is_manager(user, state)
    items = _visible(state, user, manager, collect_items(state))
    rows = _buckets(state, items)
    F._json(handler, {
        "ok": True, "manager": manager,
        "totals": {"files": sum(int(i.get("files") or 1) for i in items), "size": sum(int(i.get("size") or 0) for i in items),
                   "events": len({i.get("event_id") for i in items if i.get("event_id")}),
                   "groups": len(rows), "people": len({i.get("by") for i in items if i.get("by")})},
        "groups": rows,
        "events": [{"id": e.get("id"), "label": _label(e), "date": e.get("date") or "",
                    "class_label": (e.get("class_label") or "待定")} for e in state.get("events", [])],
    })


def _zip_bytes(state, items, title):
    buf = io.BytesIO()
    lines = ["%s" % title, "导出时间：%s（北京时间）" % time.strftime("%Y-%m-%d %H:%M:%S"), ""]
    used = set()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for it in items:
            path = None
            if it.get("kind") == "case":
                path = F_case_path(it)
            else:
                path = F_res_path(state, it)
            if path is None:
                lines.append("缺失\t%s\t%s" % (it.get("name"), it.get("by_name")))
                continue
            folder = "%s/%s" % (re.sub(r"[\\/:*?\"<>|]", "_", it.get("event_label") or "未关联场次"),
                                re.sub(r"[\\/:*?\"<>|]", "_", it.get("group") or "未分组"))
            name = re.sub(r"[\\/:*?\"<>|]", "_", it.get("name") or "file")
            arc = "%s/%s" % (folder, name)
            n = 2
            while arc in used:
                base, dot, ext = name.rpartition(".")
                arc = "%s/%s(%d)%s" % (folder, base if dot else name, n, ("." + ext) if dot else "")
                n += 1
            used.add(arc)
            try:
                z.write(str(path), arc)
            except Exception:
                lines.append("读取失败\t%s\t%s" % (arc, it.get("by_name")))
                continue
            lines.append("%s\t%d 字节\t%s\t%s" % (arc, int(it.get("size") or 0), it.get("by_name"), it.get("at")))
        z.writestr("清单.txt", "\n".join(lines) + "\n")
    return buf.getvalue()


def F_case_path(it):
    F = _F()
    p = F.CLASSROOM_DIR / "cases" / ("%s.zip" % it.get("id"))
    return p if p.is_file() else None


def F_res_path(state, it):
    F = _F()
    rid = it.get("id")
    res = next((x for x in state.get("resources", []) if x.get("id") == rid), None)
    if not res:
        return None
    p = F.CLASSROOM_DIR / "resources" / str(res.get("saved_as") or "")
    return p if p.is_file() else None


def handle_get_collect_zip(handler, path):
    F = _F()
    user = F._require_org_user(handler)
    if not user:
        return
    state = F._load_state()
    if not F._has_classroom_access(user, state):
        return F._error(handler, "当前账号未获 FDE 课堂工作台授权", 403)
    qs = F.up.parse_qs(F.up.urlparse(path).query)
    eid = (qs.get("event_id") or [""])[0].strip()
    grp = (qs.get("group") or [""])[0].strip()
    manager = F._is_manager(user, state)
    items = _visible(state, user, manager, collect_items(state))
    if eid:
        items = [i for i in items if i.get("event_id") == eid]
    if grp:
        items = [i for i in items if i.get("group") == grp]
    if not items:
        return F._error(handler, "这个范围里还没有可打包的文件", 404)
    title = "文件收集站 · %s%s" % (eid or "全部场次", (" · " + grp) if grp else "")
    raw = _zip_bytes(state, items, title)
    name = "collect-%s%s.zip" % (eid or "all", ("-" + grp) if grp else "")
    tmp = F.CLASSROOM_DIR / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    out = tmp / name
    out.write_bytes(raw)
    F._send_file(handler, out, name)
    try:
        out.unlink()
    except Exception:
        pass


def handle_get_collect_file(handler, path):
    F = _F()
    user = F._require_org_user(handler)
    if not user:
        return
    state = F._load_state()
    if not F._has_classroom_access(user, state):
        return F._error(handler, "当前账号未获 FDE 课堂工作台授权", 403)
    qs = F.up.parse_qs(F.up.urlparse(path).query)
    fid = (qs.get("id") or [""])[0].strip()
    kind = (qs.get("kind") or ["file"])[0].strip()
    if kind == "case":
        p = F.CLASSROOM_DIR / "cases" / ("%s.zip" % fid)
        return F._send_any_file(handler, p, "%s.zip" % fid)
    res = next((x for x in state.get("resources", []) if x.get("id") == fid), None)
    if not res or not F._resource_visible(user, res, state):
        return F._error(handler, "文件不存在或无权访问", 404)
    p = F.CLASSROOM_DIR / "resources" / str(res.get("saved_as") or "")
    F._send_any_file(handler, p, res.get("original_name") or res.get("title") or "resource")


def handle_post_case_attach_event(handler, path):
    """给已有成果归档补关联场次/分组（官方整理用）。"""
    F = _F()
    user = F._require_manager(handler)
    if not user:
        return
    state = F._load_state()
    body = F._read_json_body(handler) or {}
    cid = str(body.get("id") or "")
    item = next((c for c in state.get("case_uploads", []) if c.get("id") == cid), None)
    if item is None:
        return F._error(handler, "没有这条归档记录", 404)
    before = dict(item)
    if body.get("event_id"):
        item["event_id"] = str(body.get("event_id"))
    if body.get("group"):
        item["group"] = str(body.get("group"))
    F._audit(state, user, "归档补关联场次", cid, before, item, str(body.get("reason") or "整理归档"))
    F._save_state(state)
    F._json(handler, {"ok": True, "case": item})

