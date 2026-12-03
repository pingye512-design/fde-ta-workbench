# -*- coding: utf-8 -*-
"""把「踩过的坑」和「设计思路解决了什么」两页插到数字人之后，并重排页码。"""
import io, re, os

P = r"C:\Users\24477\AccioWork\2026-11-17-14-41-10-675-b5bf00c8\_work\build_deck.py"
src = io.open(P, encoding="utf-8").read()

NEW = u'''
# ───────────────────────── 14 踩过的坑
s = base(prs, "purple", C["lav"])
header(s); section(s, "10", "踩过的坑：五个真实故障", "每一条都先定位到行号，再动手改；没定位清楚就不改", "purple")
rows = [
    ("密码查不回来", "「密码是多少」——库里只有 salt + sha256，没有明文", "hash_password 不可逆，org_auth.py 里只有 init/invite/pending，没有 reset", "补 reset 脚本 + force_password_change 名单，首登强制改密；只重置从未登录的两个账号，不动作废已生效的密码", "pink"),
    ("登录 IP 一片空白", "sessions.ip / audit_log.ip 字段都在，值全是空字符串", "_client_ip 只读 X-Forwarded-For 首段；issue_session 根本没把 ip 传进去", "nginx 补透传 X-Real-IP，issue_session 补 ip 参数；已定位，改造待上线", "blue"),
    ("扫码落错页", "扫官方码也跳学员首页，三个身份进同一个地方", "QR_TARGETS 里五个 target 指向同一个地址", "五个 target 五个落点；旧码由 join.html 在 400ms 内 replace 到新地址，不重印", "teal"),
    ("改个字段，状态文件缩水 30K", "289568B → 259594B，看着像丢了数据", "我的 json.dumps(indent=1) 与服务器原格式不同，只是缩进变了", "先核 key 集合 / assignments 16→17 / audit 120→121，确认无损；改用应用自身 _save_state 的格式", "purple"),
    ("磁盘 99%，站点 502", "SQLite 写 WAL 报 disk I/O error，7 小时被 systemd 重启 6779 次", "根分区满：不是代码问题，是磁盘问题", "按收益排序清理释放 6.3G 回到 81%；此后定下写入前快照 + 水位监控", "pink"),
]
for i, (sym, symd, diag, fix, ac) in enumerate(rows):
    y = 112 + i * 58
    rect(s, 39.6, y, 870.8, 52, fill=C["card"], line=C["border"], radius=0.07)
    rect(s, 39.6, y, 2.6, 52, fill=C[ac], radius=0.5)
    tb(s, 52, y + 4, 150, 44, sym, 8.4, C["ink"], bold=True, anchor=MSO_ANCHOR.MIDDLE, spacing=1.35)
    tb(s, 206, y + 4, 216, 44, symd, 7.6, C["muted"], anchor=MSO_ANCHOR.MIDDLE, spacing=1.35)
    tb(s, 430, y + 4, 216, 44, diag, 7.6, C["body"], anchor=MSO_ANCHOR.MIDDLE, spacing=1.35)
    tb(s, 654, y + 4, 244, 44, fix, 7.6, C["ink"], anchor=MSO_ANCHOR.MIDDLE, spacing=1.35)
tb(s, 39.6, 404, 870, 14, "还有一条没解决：审计里写的是 role=「官方」，库里实查是 fde_student，前四个官方账号还没批量改成 official_teacher——改前要备份，改后要补 COUNT 核对。", 7.8, C["pink"])
takeaway(s, "先定位到行号，再动手；定位不到就先别改。", "lav", "purple")
footer(s, 14)

# ───────────────────────── 15 设计思路解决了什么
s = base(prs, "teal", C["mint"])
header(s); section(s, "11", "设计思路解决了什么", "四个决策，各自换掉一类麻烦，也各自带一个代价", "teal")
head = ["决策", "解决的具体问题", "付出的代价"]
for i, h in enumerate(head):
    tb(s, [56, 300, 700][i], 110, [230, 380, 230][i], 14, h, 8.2, C["muted"], bold=True)
dec = [
    ("账号库与课堂状态分两处", "一场课要改几百次名册和成果，怎么折腾都不影响登录", "两处要认得同一个用户名"),
    ("状态单文件 + 写入前快照", "改坏了换回上一份，不用找备份、不用等 DBA", "数据量上限锁死在一台机器"),
    ("权限在服务端判 + 白名单", "加人不漏数据，删人当场失效；不看前端脸色", "每次请求多读一次状态"),
    ("审计与业务写同一次写入", "每个改动都能回溯到人、时间、前后值", "每条写入多背一段 JSON"),
    ("二维码按 target 出码", "入口即身份，不靠人记住该点哪个 tab", "五个码要维护五个落点"),
]
for i, (a, b, c2) in enumerate(dec):
    y = 130 + i * 50
    rect(s, 39.6, y, 870.8, 44, fill=C["card"], line=C["border"], radius=0.07)
    tb(s, 56, y, 232, 44, a, 8.6, C["teal"], bold=True, anchor=MSO_ANCHOR.MIDDLE, spacing=1.3)
    tb(s, 300, y, 386, 44, b, 8.4, C["ink"], anchor=MSO_ANCHOR.MIDDLE, spacing=1.3)
    tb(s, 700, y, 200, 44, c2, 7.8, C["muted"], anchor=MSO_ANCHOR.MIDDLE, spacing=1.3)
tb(s, 39.6, 384, 870, 14, "一句话：设计不是选最先进的技术，是让「出错的时候还能退回来」。", 9.2, C["body"], bold=True)
for i, (k, v, ac) in enumerate([("3 个 Excel", "→ 1 处可查", "pink"), ("2 个微信群", "→ 0 个", "purple"),
                                ("0 条记录", "→ 121 条审计", "teal")]):
    x = 39.6 + i * 296
    rect(s, x, 402, 278, 22, fill=C["card"], line=C["border"], radius=0.4)
    tb(s, x + 12, 402, 254, 22, k + "  " + v, 7.8, C[ac], bold=True, anchor=MSO_ANCHOR.MIDDLE)
takeaway(s, "能被复用的不是代码，是这四个「用别的东西换掉麻烦」的取舍。", "mint", "teal")
footer(s, 15)

'''

marker = u"# ───────────────────────── 14 复刻指令"
assert marker in src, "marker missing"

# 先按倒序重排原有页码/编号，再插入新页
src = src.replace(u"footer(s, 16)", u"footer(s, 18)")
src = src.replace(u"footer(s, 15)", u"footer(s, 17)")
src = src.replace(u"footer(s, 14)", u"footer(s, 16)")
src = src.replace(u'section(s, "11", "附：这段指令', u'section(s, "13", "附：这段指令')
src = src.replace(u'section(s, "10", "复刻指令：五段话就能重做一遍"', u'section(s, "12", "复刻指令：五段话就能重做一遍"')

src = src.replace(marker, NEW.lstrip("\n") + marker, 1)

io.open(P, "w", encoding="utf-8", newline="\n").write(src)
print("patched, bytes:", len(src))
