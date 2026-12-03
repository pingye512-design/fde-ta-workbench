# -*- coding: utf-8 -*-
"""把「今日进程时间轴 + 在线客服」模块注入 ta_dashboard.html，并生成本地预览截图。"""
import io, json, os, re, subprocess, sys

W = r"C:\Users\24477\AccioWork\2026-11-17-14-41-10-675-b5bf00c8\_work"
BASE = os.path.join(W, "ta_server.html")
PATCHED = os.path.join(W, "ta_patched.html")
BLOCK = io.open(os.path.join(W, "wb_agenda_block.html"), encoding="utf-8").read()
SCHED = io.open(os.path.join(W, "wb_sched_block.html"), encoding="utf-8").read()
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
OUT = os.path.join(W, "ui_shots")
B1, B2 = "<!-- WB-AGENDA:BEGIN -->", "<!-- WB-AGENDA:END -->"
S1, S2 = "<!-- WB-SCHED:BEGIN -->", "<!-- WB-SCHED:END -->"


def patch(html):
    html = re.sub(re.escape(B1) + r".*?" + re.escape(B2), "", html, flags=re.S)
    html = re.sub(re.escape(S1) + r".*?" + re.escape(S2), "", html, flags=re.S)
    assert "</body>" in html
    return html.replace("</body>", BLOCK + "\n" + SCHED + "\n</body>", 1)


def build_preview(patched, date_stub):
    state = json.load(io.open(os.path.join(W, "_state.json"), encoding="utf-8"))
    fix = dict(state)
    fix["ok"] = True
    fix["mode"] = "ta"
    fix["submissions"] = state.get("submissions") or []
    if isinstance(fix.get("fde_scores"), dict):
        fix["fde_scores"] = list(fix["fde_scores"].values())
    fix["user"] = {"username": "owner", "display_name": "示例助教 TA", "manager": True,
                   "assistant": False, "assignment": {"group": "管理员组"}}
    fix.setdefault("collaboration_roles", ["组长", "主讲", "助教", "记录", "答疑", "纪律", "物料", "摄影"])
    fix.setdefault("transit_cats", [])
    fix.setdefault("transit_city_cats", [])
    fix.setdefault("transit_city_labels", {})
    fix.setdefault("archive_prompt", "")
    stub = """<style>.intro-mask{display:none!important}</style>
<script>
%s
window.__FIX__ = %s;
(function(){
  window.fetch = function(u){
    var s = (typeof u === 'string') ? u : ((u && u.url) || '');
    if (s.indexOf('/api/fde-submit/classroom') === 0 && s.indexOf('/qr') < 0) {
      return Promise.resolve(new Response(JSON.stringify(window.__FIX__),
        {status:200, headers:{'Content-Type':'application/json'}}));
    }
    return Promise.reject(new Error('offline-preview'));
  };
})();
</script>
""" % (date_stub, json.dumps(fix, ensure_ascii=False))
    return patched.replace("</head>", stub + "</head>", 1)


DATE_STUB = """(function(){
  var REAL = Date, FIXED = new REAL(2026, 10, 29, 14, 35, 0).getTime();
  function D(){ if(!(this instanceof D)) return new REAL(FIXED).toString();
    return arguments.length ? new REAL(arguments[0],arguments[1]||0,arguments[2]||1,arguments[3]||0,arguments[4]||0,arguments[5]||0)
      : new REAL(FIXED); }
  D.prototype = REAL.prototype; D.now = function(){return FIXED;};
  D.parse = REAL.parse; D.UTC = REAL.UTC;
  window.Date = D;
})();"""


def shot(page, name, tail="", h=1180, w=1440):
    html = page
    if tail:
        html = html.replace("</body>", "<script>" + tail + "</script></body>", 1)
    p = os.path.join(W, "_shot_%s.html" % name)
    io.open(p, "w", encoding="utf-8").write(html)
    png = os.path.join(OUT, name)
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-sandbox",
                    "--window-size=%d,%d" % (w, h), "--virtual-time-budget=9000",
                    "--screenshot=" + png, "file:///" + p.replace("\\", "/")],
                   capture_output=True, timeout=180)
    print(name, "OK" if os.path.exists(png) else "FAIL", os.path.getsize(png) if os.path.exists(png) else 0)


base = io.open(BASE, encoding="utf-8").read()
patch_ok = patch(base)
io.open(PATCHED, "w", encoding="utf-8").write(patch_ok)
print("patched bytes", len(patch_ok), "delta", len(patch_ok) - len(base))

prev = build_preview(patch_ok, DATE_STUB)
shot(prev, "ui-05-agenda-modal.png", h=1100)
shot(prev, "ui-06-chat.png", h=1100,
     tail="setTimeout(function(){var c=document.getElementById('wbClose');if(c)c.click();"
          "var b=document.getElementById('wbBtnChat');if(b)b.click();"
          "var q=document.querySelector('.wb-q');if(q)q.click();},2000);")
shot(prev, "ui-07-agenda-mobile.png", h=820, w=390)
shot(prev, "ui-08-schedule.png", h=1500, tail="setTimeout(function(){var b=document.getElementById('tab-schedule');if(b)b.click();},1600);")
