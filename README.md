# 示例科技 · FDE 助教工作台（脱敏模板）

一套给「线下实训班 / FDE 精英班」助教用的单页工作台：场次、名册、成果、分组、资料、文件收集、二维码、积分与审计都在一个页面里，学员和助教扫码即用，不需要装客户端。

> 本仓库是**脱敏后的可复刻模板**。公司名、人名、域名、路径、默认密码都已替换为占位值，改几个变量即可变成你自己班的工作台。

## 这套工作台解决什么

| 现场断点 | 工作台里的做法 |
|---|---|
| 名册在 Excel、成果在群里、资料靠微信发 | 名册 / 成果 / 资料 / 文件收集站收进同一页，按「场次 → 组」归档 |
| 谁改了什么说不清 | 每次写入落一版前快照 + 审计（人 / 时间 / IP / 前后值） |
| 学员手机打不开网页 | 纯静态页 + 单个本地 API 进程，手机浏览器直接进 |
| 助教交替接手就断档 | 状态是单文件 JSON，交接只交接一个文件 |
| 同一场次两个人各建一个「1组」 | 场次全局唯一 + 同场同组唯一，撞组自动给先建组的人推确认提醒 |
| 交上来的文件找不到 | 文件收集站按场次 / 组归堆，带提交人、IP、时间，整场或整组一键打 ZIP |

## 能力清单

- **场次**：一次录入后全局复用，同一「日期 + 场地」不会重复建场；班种按 1 天 = 敏捷班 / 2 天 = 深度班自动判定，卡片上有「敏 / 深」角标。
- **名册 / 成果 / 资料**：按场次分组，支持星标与定位。
- **分组与抢组**：同一场次同一个组只能有一条有效记录；重复创建返回「N组已创建，请确认你的带组信息是否有误」，并给先建组的人推一条可回「是 / 否」的提醒；不知道自己是几组时允许先建群、组号留待管理员后补。
- **文件收集站**：学员 / 助教 / 老师交的文件按场次归堆，显示提交人、IP、时间，支持整场 / 整组下载 ZIP（内含清单）。
- **扫码建组（免登录）**：管理员生成二维码 → 助教 / 官方 / 场地在手机或微信里扫码，选场次、填姓名和组号即建组；可**限定姓名白名单**，只有名单里的人能建，码可随时停用。
- **账号中心**：注册审核、登录、会话、角色（管理员 / 官方 / 助教 / 场地 / 学员）、强制改密、全量审计。
- **今日进程 / 在线客服 / 课程表**：按议程时间轴高亮当前环节，客服悬浮窗按当前时间回答「讲到哪了」。

## 目录

```
backend/fde_web_submit.py     主服务：路由、场次、名册、成果、资料、二维码
backend/fde_groups.py         分组：班种判定、组号解析、抢组提醒
backend/fde_collect.py        文件收集站：归堆、ZIP 打包
backend/fde_scan.py           扫码建组：取码、白名单、停用
backend/org_auth.py           账号与会话（SQLite）
backend/org_auth_routes.py    账号中心路由
static/ta_dashboard.html      助教工作台前端（单文件）
static/account.html|.js       账号中心
static/scan-group.html        扫码建组页（手机 / 微信内打开）
static/join.html              学员自助开通
static/relay.html             6 位取码收件箱
static/fde_submit.html        学员提交台
static/home.html              服务中心
deck/                         生成分享 PPT 的 python-pptx 脚本
tools/desense.py              推送前脱敏脚本（文本 + PPTX）
助教工作台.pptx                 对外分享用 PPT（24 页，页眉页脚保留真实署名）
```

## 复刻：只改这几个变量

| 变量 | 位置 | 说明 |
|---|---|---|
| `DEFAULT_PASSWORD` | `backend/fde_web_submit.py` | **必须先改**，当前是 `CHANGE_ME_BEFORE_USE` |
| `QR_SITE` | `backend/fde_web_submit.py` | 换成你自己的域名，二维码落点靠它 |
| 公司名 / 班级名 | `static/ta_dashboard.html` 标题、`settings.name` | 页面标题与分享文案 |
| 场次 | `state.json` 的 `events[]` | 日期 / 时间 / 城市 / 地址 / 标题 / 议程 |
| 分组数 | `settings.group_count` | 决定名册分组 |
| 角色名 | `org_roles` | 管理员 / 官方 / 助教 / 学员 |

## 部署要点

- 静态页放 nginx 下（`location /account/ { alias ...; }`），API 走 `proxy_pass` 到本机单进程；
- 上传体积上限与超时放宽：`client_max_body_size 300m`、`proxy_read_timeout 600s`；
- 两处存储：`data/org_auth.sqlite3`（账号 / 会话 / 审计）与 `uploads/_classroom/state.json`（课堂业务）。**备份就是拷这两个文件**。

## 脱敏流程（每次推送前必跑）

```bash
python tools/desense.py scan backend/*.py static/*      # 文本：有命中就是没脱干净，退出码 1
python tools/desense.py text <原始文件> <目标文件>        # 文本源码脱敏
python tools/desense.py pptx <原始.pptx> <目标.pptx>      # PPT：逐 run 替换，保留排版
python tools/desense.py scan <目标.pptx>                # PPT：只按 ppt 规则查
```

想让它每次自动拦：`git config core.hooksPath .githooks`（仓库自带 `pre-push` 钩子，命中即中止推送）。

规则集中在 `tools/desense.map.txt`（真实规则，已 gitignore；模板见 `desense.map.example.txt`），`scope` 分三档：

- `text`：只改源码——公司名、真实姓名、默认密码、部署账号；
- `ppt`：只改 PPT——真实排期（城市名）；
- `both`：两边都改——域名、服务器路径、会话 cookie 名。

PPT 的署名**有意保留**：每页页眉的公司名 + 助教姓名、页脚的岗位署名都照原样，因此公司名与姓名规则只挂在 `text`，PPT 扫描也只看 `ppt` 规则。源码文案里的真实助教姓名统一换成「管理员」。

> 仓库版本与线上版本是有意的分叉：线上跑真实名字，仓库跑占位名。**不要用仓库版本直接覆盖线上**，否则页面文案会变成「管理员」。

## 限制

- 扫码建组是免登录的，安全性靠「码不公开 + 姓名白名单 + 可停用」三件事，无法验证扫码的人到底是谁；要真身份就得接微信授权登录（需企业认证 + 域名备案）。
- 单进程 + 单文件状态：适合一个人长期运维，不适合多人高频并发写入。
