/* 本系统使用指南 —— 唯一数据源（Single Source of Truth）
 *
 * 维护约定：FDE 课堂工作台/账号中心 任何功能变动（新增入口、改流程、改权限、
 * 改上传/取件方式）都必须同步修改本文件的 roles[].bullets 与 updated 日期，
 * 页面会自动跟随，不需要改 HTML。
 * 使用处：/account/ 登录注册页顶部「本系统使用指南」；工作台「使用指南」入口。
 * 文案里的蓝色字全部是超链接：工作台版块用 /fde-submit/ta/#版块名 直接定位。
 */
window.RB_GUIDE = {
  title: '本系统使用指南',
  ver: 'v1.1',
  updated: '2026-12-02',
  note: '功能有变动时同步更新本指南（static/system-guide.js）',
  roles: [
    {
      id: 'student',
      label: '学员（嘉宾）',
      short: '学员',
      bullets: [
        '账号：用助教发给你的<b>账号 + 密码</b>登录；首次登录会要求改密码，忘记密码找助教重置。',
        '交作业：登录后进 <a href="/fde-submit/">FDE 提交工作台</a>（<a href="/fde-submit/">example.com/fde-submit/</a>），按场次上传文件。',
        '拖拽投递：<a href="/fde-submit/">网页工作台</a> / <a href="/echo/owner-client.html">小仁同学聊天窗口</a> / <a href="/fde-submit/ta/#overview">助教工作台投递区</a> 三个地方都能直接把文件拖进去，不用点上传按钮。',
        '打不开网页：向助教要 <b>6 位取件码</b>，打开 <a href="/account/relay.html">example.com/account/relay.html</a> 后填码即可上传或下载，无需登录。',
        '看不到内容：说明还没分配组别或场次，联系助教补录后再刷新。',
      ],
      tip: '建议用 Edge / Chrome 打开；账号仅本人使用，不要转发页面链接。',
    },
    {
      id: 'assistant',
      label: '助教',
      short: '助教',
      bullets: [
        '入口：<a href="/fde-submit/ta/">FDE 助教工作台</a>；<a href="/fde-submit/ta/#modules">模块介绍</a> 里能看到每个版块做什么，顶部搜索框输入关键字也可直达。',
        '场次与学员：<a href="/fde-submit/ta/#events">场次与学员</a>——建场次、导入名单、分组、角色分工、设置课代表 / 组长。',
        '文件共享：<a href="/fde-submit/ta/#files">文件共享</a> 上传资料时选可见范围（全部 / 指定人 / 本组 / 本场次）；组内上传开关在 <a href="/fde-submit/ta/#overview">总览 · 课堂设置</a>。',
        '教师机收发：<a href="/fde-submit/ta/#overview">总览 · 收发通道</a> 拖文件即生成 <b>取件码</b>；学员投上来的文件在<b>接收清单</b>里下载。',
        '评分与结业：<a href="/fde-submit/ta/#outcomes">培训成果</a> 录成绩，<a href="/fde-submit/ta/#dashboard">数据总览 · 助教计分累计</a> 记积分与费用，<a href="/fde-submit/ta/#kpi">助教 KPI</a> 看成长路径与值班周历。',
      ],
      tip: '改完权限或上传设置后，让学员刷新页面再操作。',
    },
    {
      id: 'site',
      label: '场地工作人员',
      short: '场地',
      bullets: [
        '账号：由助教预注册，课堂身份是<b>场地老师</b>，首次登录按要求改密码。',
        '上传：文件默认<b>只对本场次可见</b>，适合签到表、场地照片、设备清单等。',
        '拖拽上传：直接拖进 <a href="/fde-submit/ta/#overview">工作台投递区</a> 即可，也可以走 <a href="/account/relay.html">取件码页面</a> 上传。',
        '提示"暂未开放上传"：这是助教端的上传开关，联系助教开启后再试。',
        '可见范围：本场次学员与文件（<a href="/fde-submit/ta/#events">我的场次</a>）；全量数据总表由助教 / 官方查看。',
      ],
      tip: '场地素材建议注明场次与日期，方便助教归档。',
    },
    {
      id: 'official',
      label: '官方工作人员',
      short: '官方',
      bullets: [
        '账号：由助教按腾讯云侧识别码<b>预注册</b>，首次登录要求改密码。',
        '上传：文件默认<b>仅本人与助教可见</b>，需要公开时告诉助教调整可见范围。',
        '可见模块：<a href="/fde-submit/ta/#master">全量数据总表</a>、<a href="/fde-submit/ta/#outcomes">课程成效</a>、<a href="/fde-submit/ta/#quiz">助教自测</a>、<a href="/fde-submit/ta/#faq">常见问答</a>。',
        '收集材料：用 <a href="/fde-submit/ta/#overview">教师机取件码</a> 让学员免登录投递，投递内容在接收清单统一下载。',
        '拖拽上传：<a href="/fde-submit/ta/#overview">工作台投递区</a> 支持直接拖入文件。',
      ],
      tip: '账号与识别码请勿外发，避免他人冒用官方身份。',
    },
  ],
};

(function () {
  var G = window.RB_GUIDE;
  if (!G) return;
  var active = (G.roles[0] || {}).id;

  function byId(id) { return document.getElementById(id); }

  function renderRoles() {
    var box = byId('guideRoles');
    if (!box) return;
    box.innerHTML = G.roles.map(function (r) {
      return '<button type="button" role="tab" data-role="' + r.id + '"' +
        (r.id === active ? ' class="on" aria-selected="true"' : ' aria-selected="false"') +
        ' onclick="guideRole(\'' + r.id + '\')">' + r.label + '</button>';
    }).join('');
  }

  function renderBody() {
    var body = byId('guideBody');
    if (!body) return;
    var r = G.roles.filter(function (x) { return x.id === active; })[0] || G.roles[0];
    body.innerHTML = '<ol>' + r.bullets.map(function (b) { return '<li>' + b + '</li>'; }).join('') + '</ol>' +
      (r.tip ? '<div class="tip">' + r.tip + '</div>' : '') +
      '<div class="tip">更新于 ' + G.updated + ' · ' + G.note + '</div>';
  }

  window.guideRole = function (id) {
    active = id;
    var btns = byId('guideRoles') ? byId('guideRoles').children : [];
    for (var i = 0; i < btns.length; i++) {
      btns[i].className = btns[i].getAttribute('data-role') === id ? 'on' : '';
    }
    renderBody();
  };

  window.toggleGuide = function () {
    var box = byId('guide');
    if (!box) return;
    var min = box.classList.toggle('min');
    var btn = byId('guideToggle');
    if (btn) btn.textContent = min ? '展开' : '收起';
  };

  function boot() {
    renderRoles();
    renderBody();
    var qs = new URLSearchParams(location.search);
    if (qs.get('guide') === '1' && byId('guide')) {
      byId('guide').scrollIntoView({ block: 'start' });
      if (qs.get('role')) window.guideRole(qs.get('role'));
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
