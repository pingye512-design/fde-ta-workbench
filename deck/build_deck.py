# -*- coding: utf-8 -*-
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from deck_lib import *          # noqa
from deck_lib import C, FONT, MONO, _ea, rgb
from pptx import Presentation
from pptx.util import Pt
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR

OUT = r"H:\Renba\WorkBuddy\projects\org-account-center\江西仁霸-叶萍Sally-助教工作台.pptx"
CRUMB = "《江西仁霸新材料公司-叶萍Sally-助教工作台》"

prs = Presentation()
prs.slide_width = Pt(W)
prs.slide_height = Pt(H)


def code_block(s, x, y, w, h, lines, size=8.2, accent="purple"):
    rect(s, x, y, w, h, fill="#FBFAF7", line=C["border"], radius=0.03)
    rect(s, x, y, 2.6, h, fill=C[accent])
    box = s.shapes.add_textbox(Pt(x + 12), Pt(y + 9), Pt(w - 22), Pt(h - 16))
    tf = box.text_frame
    tf.word_wrap = False
    tf.margin_left = 0; tf.margin_right = 0; tf.margin_top = 0; tf.margin_bottom = 0
    for i, ln in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.line_spacing = 1.32
        p.space_after = Pt(0)
        r = p.add_run(); r.text = ln if ln else " "
        r.font.size = Pt(size); r.font.name = MONO
        stripped = ln.strip()
        muted = stripped.startswith(("/*", "//", "*", "…", "<!--"))
        r.font.color.rgb = rgb(C["muted"] if muted else C["ink"])
        _ea(r, MONO)
    return box


# ───────────────────────── 01 封面
s = base(prs, "pink", C["pinkbg"])
tb(s, 44.6, 36, 620, 19, CRUMB, 9, C["muted"])
tb(s, 43.2, 84, 700, 62, "把助教工作台\n做成一台机器", 40, C["ink"], bold=True, spacing=1.1)
tb(s, 44.6, 216, 660, 22, "一场线下课的后台：名册、成果、证书、资料、留痕，全在一处", 15, C["body"])
rect(s, 44.6, 252, 644.4, 44.6, fill=C["card"], line=C["border"], radius=0.5)
circle(s, 66, 274.3, 7.9, C["pink"])
tb(s, 78, 252, 600, 44.6, "不是又一个表格，是把助教现场的动作固定成流程。", 12.5, C["ink"], bold=True, anchor=MSO_ANCHOR.MIDDLE)
stat(s, 44.6, 318, "2 场", "已落库场次", "长沙 11-29 / 合肥 12-05", "pink")
stat(s, 264.2, 318, "17 个", "课堂身份", "管理员 / 助教 / 官方 / 学员", "pink")
stat(s, 483.8, 318, "121 条", "审改留痕", "谁改了什么，可回溯", "pink")
tb(s, 44.6, 432, 460, 24, "叶萍 Sally", 14, C["ink"], bold=True)
tb(s, 44.6, 458, 500, 20, "江西仁霸新材料公司 ｜ 产品运营 / 数字化负责人", 9.5, C["body"])
tb(s, 44.6, 480, 500, 20, "FDE 精英班 · 助教岗", 9, C["faint"])
for i, (t, col) in enumerate([("入口", "purple"), ("现场", "pink"), ("留痕", "teal"), ("对外", "blue")]):
    yy = 168 + i * 43.2
    rect(s, 714.2, yy, 201.6, 33.1, fill=C[{"purple": "lav", "pink": "pinkbg", "teal": "mint", "blue": "bluebg"}[col]], radius=0.5)
    tb(s, 714.2, yy, 201.6, 33.1, t, 9.6, C[col], bold=True, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)

# ───────────────────────── 02 它是什么
s = base(prs, "purple", C["lav"])
header(s); section(s, "00", "它是什么：一个页面，三张脸", "同一个地址，学员、助教、官方看到的东西不一样", "purple")
cards = [("学员", "扫码登录后只看自己那组：交成果、看通知、看排名", "bluebg", "blue"),
         ("助教", "建场次、点名册、记实到、发资料、归档成果", "pinkbg", "pink"),
         ("官方", "和助教同权，但只看到自己的出行与费用，不看别人的", "mint", "teal")]
for i, (t, d, bg, ac) in enumerate(cards):
    x = 39.6 + i * 306
    card(s, x, 122, 278, 132)
    rect(s, x, 122, 278, 4, fill=C[ac], radius=0.5)
    tb(s, x + 18, 140, 240, 22, t, 14, C["ink"], bold=True)
    tb(s, x + 18, 168, 240, 70, d, 9.8, C["body"], spacing=1.55)
tb(s, 39.6, 268, 840, 18, "三类人共用一套数据，权限在服务端判定，不是前端把按钮藏起来。", 9, C["muted"])
rows = [("账号从哪来", "官方与场地由叶萍预开通，学员扫码自助开通，首次登录强制改密码"),
        ("能看到什么", "课堂身份决定可见范围：名册、成果、证书、资料、问答、积分"),
        ("留痕到哪", "每一次改动写审计：操作人、动作、目标、前后值、原因")]
for i, (k, v) in enumerate(rows):
    y = 300 + i * 40
    rect(s, 39.6, y, 870.8, 34, fill=C["card"], line=C["border"], radius=0.08)
    tb(s, 56, y, 110, 34, k, 9.5, C["purple"], bold=True, anchor=MSO_ANCHOR.MIDDLE)
    tb(s, 176, y, 720, 34, v, 9.5, C["body"], anchor=MSO_ANCHOR.MIDDLE)
takeaway(s, "先把「谁能看到什么」定死，页面才敢往下做。", "lav", "purple")
footer(s, 2)

# ───────────────────────── 03 为什么做
s = base(prs, "pink", C["pinkbg"])
header(s); section(s, "01", "为什么要有它：现场的三个断点", "不是效率问题，是信息在三个地方断掉了", "pink")
gaps = [("断点一", "名单在 Excel，实到靠喊", "开场十分钟还在对「谁来了、谁没来」，下午换组就再也对不上。"),
        ("断点二", "成果在微信群，交了就沉底", "ZIP 混在聊天记录里，谁交了、结构对不对、要不要返工，全靠人记。"),
        ("断点三", "承诺在现场，兑现靠回忆", "积分、证书、考试券说出口容易，事后没有一条可查的记录。")]
for i, (tag, t, d) in enumerate(gaps):
    x = 39.6 + i * 306
    card(s, x, 122, 278, 190)
    tb(s, x + 18, 140, 200, 16, tag, 8.3, C["pink"], bold=True, font=MONO)
    tb(s, x + 18, 162, 240, 44, t, 13, C["ink"], bold=True, spacing=1.3)
    tb(s, x + 18, 216, 242, 80, d, 9.5, C["body"], spacing=1.6)
tb(s, 39.6, 330, 850, 18, "三件事的共同点：都在「现场」发生，都靠人脑记，都在课后失效。", 9, C["muted"])
takeaway(s, "把现场动作固定成流程，人只负责判断，不负责记忆。", "lav", "purple")
footer(s, 3)

# ───────────────────────── 04 模块地图
s = base(prs, "purple", C["lav"])
header(s); section(s, "01", "一张图看完：七个模块", "每个模块都对应现场的一个动作，不是功能罗列", "purple")
mods = [("场次", "议程 OCR 自动建场次：日期、地址、讲师、分组", "mint", "teal"),
        ("名册", "企业、岗位、应到/实到、协作标记、临场变更", "pinkbg", "pink"),
        ("成果", "ZIP 上传 + 结构检测，自动归档到场次与小组", "bluebg", "blue"),
        ("激励", "团队排名、个人前五、最佳助教规则联动", "lav", "purple"),
        ("资料", "月 - 城市 - 场次三级归类，扫码可取", "mint", "teal"),
        ("问答", "常见问题一处维护，学员端直接查", "bluebg", "blue"),
        ("出行", "车票机票打车归档，按场次算成本", "pinkbg", "pink"),
        ("留痕", "121 条审改记录，谁改了什么可回溯", "lav", "purple")]
for i, (t, d, bg, ac) in enumerate(mods):
    col, row = i % 4, i // 4
    x, y = 39.6 + col * 219, 122 + row * 138
    card(s, x, y, 200, 122)
    circle(s, x + 20, y + 22, 9, C[ac])
    tb(s, x + 34, y + 14, 150, 20, t, 12.5, C["ink"], bold=True)
    tb(s, x + 18, y + 48, 168, 62, d, 8.8, C["body"], spacing=1.55)
tb(s, 39.6, 400, 850, 18, "口径：场次 2 个、课堂身份 17 个、审改留痕 121 条、积分规则 5 条（均为系统内实时数据）。", 8.6, C["muted"])
takeaway(s, "七个模块里，只有「留痕」是给别人看的，其余六个都是给自己省时间的。", "lav", "purple")
footer(s, 4)

# ───────────────────────── 05 结构：架构图
s = base(prs, "teal", C["mint"])
header(s); section(s, "02", "结构：三层，两套存储", "静态页 + 一个 Python 服务 + 两类数据，没有微服务，也没有框架", "teal")

def box(x, y, w, h, title, sub, accent, bg):
    rect(s, x, y, w, h, fill=C[bg], line=None, radius=0.1)
    tb(s, x + 14, y + 12, w - 24, 20, title, 11, C["ink"], bold=True)
    tb(s, x + 14, y + 34, w - 24, h - 40, sub, 8.6, C["body"], spacing=1.5)

box(39.6, 118, 880, 58, "① 前端：五个入口页，一套视觉",
    "account.html 登录注册　·　join.html 场次报名/场地开通　·　fde_submit.html 学员提交　·　ta_dashboard.html 助教工作台　·　relay.html 取件投递", "teal", "card")
box(39.6, 190, 880, 58, "② 网关：nginx 只管两件事",
    "静态目录直接 alias 出去（/account/ → static/）；接口统一反代到 127.0.0.1:7870，并透传 X-Real-IP / X-Forwarded-For", "blue", "bluebg")
box(39.6, 262, 880, 58, "③ 应用：一个 Python 进程，两张路由表",
    "账号中心（/api/org/*：登录、注册、审核、成员）+ 课堂（/api/fde-submit/classroom/*：场次、名册、成果、资源、积分、二维码）", "purple", "lav")
box(39.6, 334, 430, 74, "④ 账号库 org_auth.sqlite3",
    "organizations / org_roles / users / user_org_roles / sessions / audit_log / registration_requests", "pink", "pinkbg")
box(489.6, 334, 430, 74, "⑤ 课堂状态 state.json",
    "场次、名册、成果、资料、问答、积分、审计；每次写入前自动留滚动快照", "teal", "mint")
for yy in (176, 248, 320):
    tb(s, 470, yy, 22, 12, "↓", 12, C["faint"], align=PP_ALIGN.CENTER)
tb(s, 39.6, 414, 850, 16, "为什么这么拆：账号是「慢数据」，一学期改几次；课堂状态是「热数据」，一场课要改几百次。分开放，热数据怎么折腾都伤不到登录。", 8.2, C["muted"])
takeaway(s, "两套数据分开存，是这个工作台唯一值得抄的结构决策。", "mint", "teal")
footer(s, 5)

# ───────────────────────── 06 可复用清单
s = base(prs, "purple", C["lav"])
header(s); section(s, "02", "可复用的部分：哪些能直接搬走", "左边是模式，右边是这一场课的具体内容；换业务只换右边", "purple")
rect(s, 39.6, 120, 424, 278, fill=C["card"], line=C["border"], radius=0.05)
tb(s, 58, 134, 380, 20, "可复用（换业务也不用改）", 12, C["purple"], bold=True)
reuse = ["RBAC 三张表：组织 / 角色 / 用户-角色，多人多身份",
         "注册三态：待审、通过、驳回 + 提交码查进度",
         "邀请码 / 预开通 / 自助开通 三条开户路径",
         "首次登录强制改密（force_password_change 名单）",
         "审计日志：操作人、动作、目标、前后值、原因",
         "二维码按 target 出码，扫码落对应身份的页面",
         "状态单文件 + 写入前自动快照，回滚只要换文件",
         "资源按「月-城市-场次」三级归类的树形渲染"]
for i, t in enumerate(reuse):
    y = 166 + i * 30
    circle(s, 64, y + 6, 5.5, C["purple"])
    tb(s, 76, y, 376, 26, t, 9.2, C["body"], spacing=1.4)
rect(s, 487.6, 120, 432, 278, fill=C["card"], line=C["border"], radius=0.05)
tb(s, 506, 134, 380, 20, "换业务要重写（这一场课自己的东西）", 12, C["pink"], bold=True)
own = ["字段：企业、岗位、应到 / 上午实到 / 下午实到",
       "规则：团队前三、个人前五、最佳助教怎么算",
       "积分：值班 10 分、线下 20 分、案例 30 分",
       "证书补寄码、群二维码这些一次性交付物",
       "场次议程 OCR 的字段映射规则",
       "企业名单与小组归属的判断口径",
       "出行与费用：只对自己可见的分离视图",
       "数字人：形象、口型帧、配音稿全部自己产"]
for i, t in enumerate(own):
    y = 166 + i * 30
    circle(s, 512, y + 6, 5.5, C["pink"])
    tb(s, 524, y, 380, 26, t, 9.2, C["body"], spacing=1.4)
tb(s, 39.6, 404, 860, 14, "判断标准：这段逻辑换一个行业还成立吗？成立就沉到「可复用」层，不成立就留在最上面。", 8.4, C["muted"])
takeaway(s, "复用不是把代码抄走，是把「模式」和「内容」拆开。", "lav", "purple")
footer(s, 6)

# ───────────────────────── 07 权限
s = base(prs, "purple", C["lav"])
header(s); section(s, "03", "权限：三张表，两个判定", "身份不是字符串，是「组织角色 + 课堂身份」两条轨", "purple")
left = [("org_roles", "角色字典：sys_admin / official_teacher / fde_instructor / fde_assistant / geek / hackathon / fde_student"),
        ("user_org_roles", "用户 × 角色 × 组织，一个人可以同时是助教和学员"),
        ("users", "账号本体：用户名、盐、密码哈希、显示名、状态")]
for i, (t, d) in enumerate(left):
    y = 118 + i * 62
    card(s, 39.6, y, 424, 54)
    tb(s, 54, y + 8, 160, 16, t, 9.6, C["purple"], bold=True, font=MONO)
    tb(s, 54, y + 26, 396, 24, d, 8.4, C["body"], spacing=1.4)
card(s, 487.6, 118, 432, 116)
tb(s, 502, 128, 400, 16, "两个判定函数决定一切", 10.5, C["ink"], bold=True)
tb(s, 502, 150, 402, 78,
   "_is_manager()　→ classroom_role 是「管理员」或「官方」？\n"
   "_has_classroom_access()　→ 在 assignments 白名单里，或本人是 sally？\n\n"
   "两个都不满足 → 403，不进页面，也不是把按钮变灰。",
   8.4, C["body"], font=FONT, spacing=1.55)
card(s, 487.6, 246, 432, 74, fill=C["pinkbg"])
tb(s, 502, 256, 400, 16, "为什么在服务端判", 10.5, C["pink"], bold=True)
tb(s, 502, 280, 404, 32, "前端藏按钮只是「不方便」，接口不校验才是漏洞；所有 /api 入口先过判定，再谈业务。", 8.6, C["body"], spacing=1.45)
tb(s, 39.6, 344, 430, 62,
   "组织角色决定「你是这个组织的什么人」，\n课堂身份决定「这一场课你能干什么」。\n两条轨分开，同一个人可以随时切换。",
   9.2, C["body"], spacing=1.7)
takeaway(s, "权限写在服务端，按钮只是提示；这两件事混起来，早晚出事。", "lav", "purple")
footer(s, 7)

# ───────────────────────── 08 场次与名册
s = base(prs, "pink", C["pinkbg"])
header(s); section(s, "04", "现场：一场课的五个动作", "从建场次到归档，助教只做判断，不做转录", "pink")
steps = [("建场次", "贴一张议程截图，OCR 出日期、地址、讲师、学员分组；缺字段标红，人工补一条就够"),
         ("点名册", "企业、岗位、应到；上午一场、下午一场分别记实到，临场换人直接改归属"),
         ("收成果", "学员交 ZIP，服务端解压看目录结构，层级不对当场退回，附一句原因"),
         ("发激励", "团队分、个人前五、最佳助教按规则算，改规则只改参数，不改代码"),
         ("归档", "按 月 / 城市 / 场次 三级落盘，课后扫码就能取，不用再翻聊天记录")]
for i, (t, d) in enumerate(steps):
    y = 118 + i * 56
    circle(s, 52, y + 14, 17, C["pink"] if i % 2 == 0 else C["purple"])
    tb(s, 45.5, y + 6, 14, 16, str(i + 1), 8.5, "#FFFFFF", bold=True, align=PP_ALIGN.CENTER, font=MONO)
    tb(s, 74, y + 2, 100, 18, t, 10.5, C["ink"], bold=True)
    tb(s, 178, y + 2, 730, 42, d, 9.2, C["body"], spacing=1.5)
rect(s, 39.6, 400, 870.8, 1, fill=C["border"])
tb(s, 39.6, 406, 860, 16, "每一动作都有对应的接口和一条审计记录；动作之间不共享内存状态，只共享 state.json。", 8.2, C["muted"])
takeaway(s, "把「我记得」换成「系统里有」，助教才敢同时管两场。", "pinkbg", "pink")
footer(s, 8)

# ───────────────────────── 09 成果与证书
s = base(prs, "teal", C["mint"])
header(s); section(s, "05", "交付：怎么证明学员真的做了", "不看他说了什么，看他交上来的目录对不对", "teal")
card(s, 39.6, 118, 424, 176)
tb(s, 56, 130, 380, 18, "成果验收：结构即规则", 11.5, C["ink"], bold=True)
tb(s, 56, 156, 392, 128,
   "① 只收 ZIP，不收回车即发的网盘链接\n"
   "② 解压后看 required_paths 是否齐全\n"
   "③ 缺文件 / 层级错 → 拒收并回一句具体原因\n"
   "④ 通过 → 落盘到场次 + 小组 + 用户名\n"
   "⑤ 未交名单实时可查，课后直接催",
   9.0, C["body"], spacing=1.75)
card(s, 487.6, 118, 432, 176)
tb(s, 504, 130, 390, 18, "激励：规则外置成参数", 11.5, C["ink"], bold=True)
tb(s, 504, 156, 400, 20, "团队分 / 个人前五 / 最佳助教", 9.4, C["teal"], bold=True)
tb(s, 504, 182, 400, 100,
   "值班 10 分 · 线下 20 分 · 案例 30 分\n"
   "最高分按「单人可拆」规则拆分，避免一人吃掉全组\n"
   "最佳助教与最高分联动：同一场只认一个口径",
   9.0, C["body"], spacing=1.75)
tb(s, 39.6, 306, 860, 18, "证书与考试券：发出去的是承诺，所以必须有补寄码和回收记录。", 9, C["muted"])
tb(s, 39.6, 330, 860, 40, "口径：以上规则在系统里以参数形式存在，换一场课只改数字，不改逻辑；这也是它能被别的班复用的原因。", 8.6, C["body"], spacing=1.5)
takeaway(s, "验收标准写进代码，人情就少了一半。", "mint", "teal")
footer(s, 9)

# ───────────────────────── 10 二维码
s = base(prs, "blue", C["bluebg"])
header(s); section(s, "06", "入口：五个码，五个落点", "扫哪个码，就落哪个身份的注册登录页，不再一律跳首页", "blue")
qrs = [("student", "/account/?role=student&next=/fde-submit/ta/", "blue"),
       ("ta", "/account/?role=ta&next=/fde-submit/ta/?as=ta", "pink"),
       ("official", "/account/?role=official&next=/fde-submit/ta/", "purple"),
       ("site", "/account/join.html?role=site", "teal"),
       ("guest", "/fde-submit/ta/?as=guest", "muted")]
for i, (k, v, ac) in enumerate(qrs):
    y = 118 + i * 48
    rect(s, 39.6, y, 870.8, 40, fill=C["card"], line=C["border"], radius=0.08)
    rect(s, 39.6, y, 3, 40, fill=C[ac], radius=0.5)
    tb(s, 58, y, 96, 40, k, 9.6, C[ac], bold=True, font=MONO, anchor=MSO_ANCHOR.MIDDLE)
    tb(s, 158, y, 740, 40, v, 9.0, C["body"], font=MONO, anchor=MSO_ANCHOR.MIDDLE)
code_block(s, 39.6, 366, 424, 56,
           ['QR_TARGETS = {"student": "/account/?role=student…",',
            '               "ta": "/account/?role=ta&next=…", …}'],
           7.4, "blue")
tb(s, 487.6, 366, 424, 56, "旧码兼容：老二维码仍指向 join.html，落地页 400ms 内自动 replace 到新地址，不必重印。", 8.6, C["body"], spacing=1.5)
takeaway(s, "入口错了，后面所有权限都是白做。", "bluebg", "blue")
footer(s, 10)

# ───────────────────────── 11 代码一：权限 + 审计
s = base(prs, "purple", C["lav"])
header(s); section(s, "07", "代码一：权限判定与留痕", "两段函数，一个决定能不能进，一个决定改了什么", "purple")
code_block(s, 39.6, 114, 870.8, 192, [
    'def _is_manager(state, user):',
    '    role = (state["assignments"].get(user) or {}).get("classroom_role", "")',
    '    return role in ("管理员", "官方")',
    '',
    'def _has_classroom_access(state, user):',
    '    if user == "sally":            # 台主永久放行',
    '        return True',
    '    return user in state["assignments"]   # 只在名册里的人能进',
    '',
    'def _audit(state, user, action, target, before, after, reason=""):',
    '    state["audit"].append({',
    '        "ts": now_iso(), "user": user, "action": action, "target": target,',
    '        "before": before, "after": after, "reason": reason, "ip": _client_ip(h),',
    '    })',
] , 7.4, "purple")
tb(s, 39.6, 314, 860, 14, "口径：状态文件是唯一事实源，函数只读不改；审计写在同一个事务里，写失败就不算改成功。", 8.4, C["muted"])
tb(s, 39.6, 336, 860, 20,
   "为什么用白名单而不是黑名单：教室里的人是「少数固定 + 偶尔临场」，用白名单漏人只会漏功能，用黑名单漏人就是漏数据。",
   9.2, C["body"], spacing=1.6)
card(s, 39.6, 366, 870.8, 48, fill=C["card"])
tb(s, 56, 372, 830, 16, "121 条审改记录里能回答的三个问题", 10, C["ink"], bold=True)
tb(s, 56, 392, 838, 20, "谁把这位学员从 A 组挪到 B 组？｜谁把最高分从 92 改成 96？｜谁在开课前十分钟删掉了一条名册？", 8.8, C["body"])
takeaway(s, "审计不是为了追责，是为了让「改一下」这件事有成本。", "lav", "purple")
footer(s, 11)

# ───────────────────────── 12 代码二：入口与首登
s = base(prs, "blue", C["bluebg"])
header(s); section(s, "08", "代码二：扫码落点与首登改密", "一个字典决定去哪，一个名单决定必须改", "blue")
code_block(s, 39.6, 116, 424, 150, [
    'QR_TARGETS = {',
    '  "student":  "/account/?role=student&next=…",',
    '  "ta":       "/account/?role=ta&next=…",',
    '  "official": "/account/?role=official&next=…",',
    '  "site":     "/account/join.html?role=site",',
    '  "guest":    "/fde-submit/ta/?as=guest",',
    '}',
    'QR_SITE = "https://renba.tech"',
    'url = QR_SITE + QR_TARGETS[target]',
    'img = segno.make(url).png(scale=8)',
], 8.0, "blue")
code_block(s, 487.6, 116, 432, 150, [
    'state["force_password_change"].append(user)',
    '',
    '# 登录接口返回：',
    '{ "ok": True, "must_change_password": True }',
    '',
    '# 前端 passwordOverlay 强制弹出，',
    '',
    '# 库中只有 salt + sha256(salt+password)，不可逆；',
    '# 所以密码只能重置，不能「查回来」。',
    '# 不填新密码就进不了工作台。',
], 8.0, "pink")
tb(s, 39.6, 280, 860, 16, "为什么密码不能「查回来」：库里只有 salt + sha256(salt+password)，没有明文，重置是唯一路径。", 8.6, C["muted"])
tb(s, 39.6, 306, 860, 60,
   "所以流程是：预开通 → 给一次性初始密码 → 首登强制改密 → 后续只走自助找回。这样即使初始密码在群里被看到，也只在第一次有效。",
   9.2, C["body"], spacing=1.6)
card(s, 39.6, 372, 870.8, 44, fill=C["card"])
tb(s, 56, 382, 840, 24, "落地效果：五个码分别落在学员 / 助教 / 官方 / 场地 / 访客的注册登录页；旧码由 join.html 在 400ms 内 replace 兼容，不用重印。", 8.8, C["body"], anchor=MSO_ANCHOR.MIDDLE)
takeaway(s, "入口、密码、权限，三件事都在服务端；前端只管把话说清楚。", "bluebg", "blue")
footer(s, 12)

# ───────────────────────── 13 数字人
s = base(prs, "pink", C["pinkbg"])
header(s); section(s, "09", "数字人：马赛克皮肤取决于四个参数", "不是生成一段视频，是把一张照片拆成能跟着声音动的零件", "pink")
paras = [("块尺寸", "18px", "越大越抽象的「马赛克」，越小越接近本人；18px 在 760 宽下刚好保住轮廓、抹掉细节", "pink"),
         ("调色板", "16 色", "量化到 16 色，皮肤与衣服的大色块才不会糊成一片", "purple"),
         ("分层", "4 层", "身体 / 手 / 嘴（3 帧） / 眼（2 帧）分别导出，只有嘴和手动", "teal"),
         ("锚点", "百分比", "全部用 left/top/width 百分比挂在身体图上，换分辨率不散架", "blue")]
for i, (k, v, d, ac) in enumerate(paras):
    col, row = i % 2, i // 2
    x, y = 39.6 + col * 440, 116 + row * 78
    card(s, x, y, 414, 68)
    rect(s, x, y, 3, 68, fill=C[ac], radius=0.5)
    tb(s, x + 16, y + 8, 70, 16, k, 8.6, C[ac], bold=True)
    tb(s, x + 86, y + 6, 60, 18, v, 11.5, C["ink"], bold=True, font=MONO)
    tb(s, x + 16, y + 28, 384, 34, d, 8.2, C["body"], spacing=1.4)
code_block(s, 39.6, 276, 424, 116, [
    '# [1] 资产侧：块化 + 调色板量化（硬边，不做插值）',
    'def mosaic(img, block=18, colors=16):',
    '    w, h = img.size',
    '    small = img.resize((w//block, h//block), Image.NEAREST)',
    '    small = small.quantize(colors=colors).convert("RGB")',
    '    return small.resize((w, h), Image.NEAREST)',
], 7.6, "pink")
code_block(s, 487.6, 276, 432, 116, [
    '/* [2] 播放侧：全部百分比锚点，跟着身体图缩放 */',
    '.pp-mouth{left:51.84%; top:36.23%; width:14.21%}',
    '.pp-eye  {left:37.37%; top:26.05%; width:14.74%}',
    '.pp-eye.r{left:61.97%; top:24.55%; width:12.11%}',
    '.pp-hand {left:12.63%; top:38.17%; width:26.84%;',
    '          transform-origin:50% 92.23%}',
], 7.6, "blue")
code_block(s, 39.6, 402, 870.8, 22, [
    'function blinkLoop(){ eyeF.forEach(e=>e.classList.add("on"));  // 睁->闭 140ms, 闭->睁 2.4~5.2s',
], 7.2, "teal")
takeaway(s, "它像人，不是因为画得像，是因为眼睛会随机眨、嘴按音节换帧。", "pinkbg", "pink")
footer(s, 13)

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

# ───────────────────────── 14 复刻指令
s = base(prs, "purple", C["lav"])
header(s); section(s, "12", "复刻指令：五段话就能重做一遍", "FDE 的思维不是「帮我做个系统」，是「先把契约写清楚，再让它动手」", "purple")
segs = [("① 场景", "谁、在哪、一场多久、现在靠什么凑合", "「线下 1 天课，助教 1 人管 30 人，现在靠 Excel + 微信群」"),
        ("② 数据契约", "实体、字段、状态机、谁写谁读", "「场次 / 学员 / 成果 / 资料 / 审计，每个字段写清类型与必填」"),
        ("③ 权限矩阵", "角色 × 资源 × 动作，服务端判", "「官方老师只读本场，助教可改名册，学员只写自己的成果」"),
        ("④ 验收清单", "每条都能点开看到，不用人解释", "「扫码能进对应页 / 缺文件被拒 / 改动有审计 / 首登必改密」"),
        ("⑤ 回滚与边界", "不许它做什么，坏了怎么退", "「不碰线上库、不改登录逻辑、每次写入前留快照」")]
for i, (k, d, eg) in enumerate(segs):
    y = 114 + i * 56
    rect(s, 39.6, y, 870.8, 52, fill=C["card"], line=C["border"], radius=0.07)
    tb(s, 56, y + 6, 76, 18, k, 9.4, C["purple"], bold=True)
    tb(s, 56, y + 28, 300, 20, d, 8.4, C["body"])
    tb(s, 372, y, 528, 52, eg, 8.2, C["muted"], font=MONO, anchor=MSO_ANCHOR.MIDDLE, spacing=1.4)
tb(s, 39.6, 400, 860, 14, "五段缺一段，做出来的东西就要返工：缺①会做错、缺②会乱、缺③会漏权、缺④会验收不清、缺⑤会出事。", 8.2, C["muted"])
takeaway(s, "指令不是需求描述，是把「做对了长什么样」提前钉死。", "lav", "purple")
footer(s, 16)


# ───────────────────────── 15 复刻指令全文
s = base(prs, "teal", C["mint"])
header(s); section(s, "13", "附：这段指令，可以直接粘进 WorkBuddy", "照抄，把「场景」那一段换成你自己的就行", "teal")
L = [
    "# 角色",
    "你是我的现场交付工程师。先不动手，先和我对齐契约，再写代码。",
    "",
    "# [1] 场景（我来填，你别猜）",
    "线下 1 天课 / 30 名学员 / 1 名助教 / 3 名官方老师。",
    "现状：名册在 Excel，成果在微信群，证书靠人记。",
    "痛点：开场对不齐名单、课后找不到成果、承诺无法兑现。",
    "",
    "# [2] 数据契约（先写字段，再写页面）",
    "sessions    场次：日期/城市/地址/讲师/分组/议程",
    "members     名册：企业/岗位/应到/上午实到/下午实到",
    "deliveries  成果：用户/ZIP/必需目录/校验结果/驳回原因",
    "resources   资料：月/城市/场次 三级树 + 链接",
    "points      积分：值班10/线下20/案例30；团队前三/个人前五",
    "audit       审计：ts/user/action/target/before/after/reason/ip",
    "状态一律用枚举，禁止自由文本；每次写入前留快照。",
    "",
    "# [3] 权限矩阵（服务端判，前端只做提示）",
    "管理员/官方：名册读写 / 成果读 / 资料读写 / 积分读写",
    "助教：名册读写 / 成果读写 / 资料读 / 积分读",
    "学员：成果只写自己的，其余只读自己那一行",
    "出行：一律只读自己，谁都不许看别人的",
    "规则：不在白名单 = 403。",
]
code_block(s, 39.6, 112, 524, 286, L, 6.9, "teal")
R = [
    "# [4] 验收清单（每条都要能点开看到）",
    "[ ] 五个码分别落到 学员/助教/官方/场地/访客 登录页",
    "[ ] 首次登录强制改密，不改就进不去",
    "[ ] 缺文件的 ZIP 被拒收，并回一句具体原因",
    "[ ] 任一改动能查到 谁/何时/从什么改成什么",
    "[ ] 重启后状态不丢（单文件 + 快照）",
    "",
    "# [5] 边界与回滚",
    "不碰线上库与登录逻辑；不引微服务/前端框架。",
    "写入前自动快照，回滚 = 换回上一份快照。",
    "每完成一段给一条可验证结果，不要一次全交。",
    "",
    "# 输出顺序",
    "先给 [2] 的字段表让我确认, 再给 [3] 的矩阵",
    "再写第一段代码。",
    "",
    "# 如果你只有 30 分钟",
    "先做 [2] [3], 页面用最丑的表格都行；",
    "能验收的东西，才有资格谈好不好看。",
]
code_block(s, 576, 112, 343.6, 286, R, 6.9, "purple")
tb(s, 39.6, 406, 870, 14, "说明：这段指令的价值不在措辞，在于它把「字段 / 权限 / 验收 / 边界」四件事排在了「动手」之前。", 8.2, C["muted"])
takeaway(s, "先写契约，再让它动手：这是唯一能复用的部分。", "mint", "teal")
footer(s, 17)

# ───────────────────────── 16 收尾
s = base(prs, "pink", C["pinkbg"])
tb(s, 44.6, 36, 620, 19, "《江西仁霸新材料公司-叶萍Sally-助教工作台》", 9, C["muted"])
tb(s, 43.2, 92, 640, 60, "用这个指令\n试试搭建自己的工作吧", 32, C["ink"], bold=True, spacing=1.35)
tb(s, 44.6, 240, 620, 22, "换掉「① 场景」，其余四段可以原样用。", 12, C["pink"], bold=True)
items = [("给自己", "先把契约写完，再让它动手。", "pink"),
         ("给团队", "权限在服务端，按钮只是提示。", "purple"),
         ("给业务", "留痕不是追责，是让改动有成本。", "teal")]
for i, (k, v, ac) in enumerate(items):
    y = 288 + i * 50
    card(s, 39.6, y, 500, 42)
    rect(s, 39.6, y, 3, 42, fill=C[ac], radius=0.5)
    tb(s, 56, y, 80, 42, k, 9.2, C[ac], bold=True, anchor=MSO_ANCHOR.MIDDLE)
    tb(s, 148, y, 380, 42, v, 9.8, C["body"], anchor=MSO_ANCHOR.MIDDLE)
rect(s, 39.6, 442, 500, 46, fill=C["card"], line=C["border"], radius=0.1)
tb(s, 56, 448, 200, 14, "源码 · 生成脚本 · 复刻指令", 8.2, C["muted"])
tb(s, 56, 464, 470, 18, "github.com/pingye512-design/fde-ta-workbench", 9.4, C["teal"], bold=True, font=MONO)
rect(s, 592, 150, 1, 300, fill=C["border"])
tb(s, 636, 176, 300, 44, "Q & A", 30, C["ink"], bold=True)
tb(s, 636, 250, 300, 20, "叶萍 Sally｜产品运营 / 数字化负责人", 10, C["body"])
tb(s, 636, 276, 300, 20, "江西仁霸新材料公司 ｜ FDE 精英班 · 助教岗", 8.6, C["faint"])
footer(s, 18)

os.makedirs(os.path.dirname(OUT), exist_ok=True)
prs.save(OUT)
print("saved:", OUT, "| slides:", len(prs.slides._sldIdLst))
