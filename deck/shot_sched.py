# -*- coding: utf-8 -*-
"""课程表页截图：管理员视角 + 学员（已参加该场）视角，验证星标与「我的记录」。"""
import io, json, os, subprocess

W = r"C:\Users\24477\AccioWork\2026-11-17-14-41-10-675-b5bf00c8\_work"
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
OUT = os.path.join(W, "ui_shots")
html = io.open(os.path.join(W, "ta_patched.html"), encoding="utf-8").read()
state = json.load(io.open(os.path.join(W, "_state.json"), encoding="utf-8"))


def make(user):
    fix = dict(state)
    fix["ok"] = True
    fix["mode"] = "ta"
    fix["submissions"] = state.get("submissions") or []
    if isinstance(fix.get("fde_scores"), dict):
        fix["fde_scores"] = list(fix["fde_scores"].values())
    fix["user"] = user
    fix.setdefault("collaboration_roles", ["组长", "主讲", "助教", "记录", "答疑", "纪律", "物料", "摄影"])
    fix.setdefault("transit_cats", [])
    fix.setdefault("transit_city_cats", [])
    fix.setdefault("transit_city_labels", {})
    fix.setdefault("archive_prompt", "")
    stub = """<style>.intro-mask{display:none!important}</style>
<script>
(function(){
  var REAL=Date, FIXED=new REAL(2026,10,29,14,35,0).getTime();
  function D(){ if(!(this instanceof D)) return new REAL(FIXED).toString();
    return arguments.length ? new REAL(arguments[0],arguments[1]||0,arguments[2]||1,arguments[3]||0,arguments[4]||0,arguments[5]||0) : new REAL(FIXED); }
  D.prototype=REAL.prototype; D.now=function(){return FIXED;}; D.parse=REAL.parse; D.UTC=REAL.UTC;
  window.Date=D;
})();
window.__FIX__ = %s;
(function(){ window.fetch=function(u){ var s=(typeof u==='string')?u:((u&&u.url)||'');
  if(s.indexOf('/api/fde-submit/classroom')===0 && s.indexOf('/qr')<0){
    return Promise.resolve(new Response(JSON.stringify(window.__FIX__),{status:200,headers:{'Content-Type':'application/json'}}));
  } return Promise.reject(new Error('offline-preview')); };})();
</script>
""" % json.dumps(fix, ensure_ascii=False)
    return html.replace("</head>", stub + "</head>", 1)


TAIL = ("setTimeout(function(){var c=document.getElementById('wbClose');if(c)c.click();"
        "var b=document.getElementById('tab-schedule');if(b)b.click();},1700);")


def shot(doc, name, tail=TAIL, h=1500, w=1440):
    body = doc.replace("</body>", "<script>" + tail + "</script></body>", 1) if tail else doc
    p = os.path.join(W, "_pre_%s.html" % name)
    io.open(p, "w", encoding="utf-8").write(body)
    png = os.path.join(OUT, name)
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-sandbox",
                    "--window-size=%d,%d" % (w, h), "--virtual-time-budget=9000",
                    "--screenshot=" + png, "file:///" + p.replace("\\", "/")],
                   capture_output=True, timeout=180)
    print(name, "OK" if os.path.exists(png) else "FAIL", os.path.getsize(png) if os.path.exists(png) else 0)


admin = {"username": "owner", "display_name": "示例助教 TA", "manager": True, "assistant": False,
         "assignment": {"group": "管理员组"}}
student = {"username": "ZL261129", "display_name": "朱龙", "manager": False, "assistant": False,
           "assignment": {"group": "第1组"}}

shot(make(admin), "ui-08-schedule.png")
shot(make(student), "ui-09-schedule-star.png")
