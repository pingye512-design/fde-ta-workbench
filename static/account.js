const API = '';
let state = { ticket: '', username: '' };

function switchTab(which){
  const isLogin = which === 'login';
  document.getElementById('tab-login').classList.toggle('on', isLogin);
  document.getElementById('tab-reg').classList.toggle('on', !isLogin);
  document.getElementById('pane-login').hidden = !isLogin;
  document.getElementById('pane-reg').hidden = isLogin;
  showAlert(isLogin ? 'login-alert' : 'reg-alert', '', '');
}

function showAlert(id, msg, kind){
  const el = document.getElementById(id);
  el.className = 'alert' + (msg ? ' on ' + kind : '');
  el.innerHTML = msg || '';
}

function togglePw(id, btn){
  const el = document.getElementById(id);
  const show = el.type === 'password';
  el.type = show ? 'text' : 'password';
  btn.textContent = show ? '隐藏' : '显示';
}

function post(path, body){
  return fetch(API + path, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    credentials: 'same-origin',
    body: JSON.stringify(body || {})
  }).then(async r => {
    let d = {};
    try { d = await r.json(); } catch(e){}
    return {status: r.status, data: d};
  });
}

function get(path){
  return fetch(API + path, {credentials: 'same-origin'})
    .then(async r => {
      let d = {};
      try { d = await r.json(); } catch(e){}
      return {status: r.status, data: d};
    });
}

function safeNext(){
  const raw = new URLSearchParams(location.search).get('next') || '';
  return raw.startsWith('/') && !raw.startsWith('//') ? raw : '';
}

function finishLogin(){
  get('/api/org/whoami').then(({data}) => {
    const user = data && data.user;
    const roles = user && Array.isArray(user.roles) ? user.roles.map(r => r.code) : [];
    const target = safeNext() || (roles.includes('fde_assistant') ? '/fde-submit/ta/' : '');
    if (target) {
      setTimeout(() => location.replace(target), 220);
      return;
    }
    renderUser();
  }).catch(() => renderUser());
}

/* ── 登录 ── */
function doLogin(){
  const user = document.getElementById('li-user').value.trim();
  const pass = document.getElementById('li-pass').value;
  if (!user || !pass) return showAlert('login-alert', '请填用户名和密码', 'err');

  const btn = document.getElementById('li-btn');
  btn.disabled = true;
  btn.innerHTML = '<span class="spin"></span>登录中…';
  showAlert('login-alert', '', '');

  post('/api/org/login', {username: user, password: pass}).then(({status, data}) => {
    btn.disabled = false;
    btn.textContent = '登 录';
    if (data && data.ok) {
      showAlert('login-alert', '登录成功', 'ok');
      finishLogin();
    } else {
      showAlert('login-alert', (data && data.msg) || '登录失败，请重试', 'err');
    }
  }).catch(() => {
    btn.disabled = false;
    btn.textContent = '登 录';
    showAlert('login-alert', '网络异常，请稍后重试', 'err');
  });
}

function renderUser(){
  get('/api/org/whoami').then(({data}) => {
    if (!data || !data.user) return;
    const u = data.user;
    document.getElementById('login-form').hidden = true;
    document.getElementById('login-done').hidden = false;
    document.getElementById('who-nm').textContent = (u.display_name || u.username);
    const roles = (u.roles || []).map(r => r.name).join(' · ') || '成员';
    document.getElementById('who-rl').textContent = roles + ' · ' + u.username;
    document.getElementById('who-av').textContent =
      (u.display_name || u.username || 'U').slice(0, 1).toUpperCase();
    applyEntryRole();
  });
}

/* 按课堂身份决定主入口：助教/官方/场地 → 助教工作台；学员 → 提交工作台 */
function applyEntryRole(){
  const main = document.getElementById('entry-main');
  if (!main) return;
  get('/api/fde-submit/classroom').then(({status, data}) => {
    if (status !== 200 || !data || !data.ok) return;
    const u = data.user || {};
    const cr = String(u.classroom_role || (u.assignment || {}).classroom_role || '').trim();
    const staff = !!u.manager || ['助教', '官方', '场地'].indexOf(cr) >= 0;
    main.href = staff ? '/fde-submit/ta/' : '/fde-submit/';
    main.textContent = staff ? '进入 FDE 助教工作台' : '进入 FDE 提交工作台';
  }).catch(() => {});
}

/* 取件码 / 投递码 → 收发页 */
function openRelay(){
  const el = document.getElementById('entry-code');
  const code = (el && el.value || '').toUpperCase().replace(/[^A-Z0-9]/g, '');
  if (code.length !== 6) return showAlert('login-alert', '请输入 6 位取件码或投递码', 'err');
  location.href = '/account/relay.html?c=' + code;
}

function doLogout(){
  post('/api/org/logout', {}).then(() => {
    document.getElementById('login-form').hidden = false;
    document.getElementById('login-done').hidden = true;
    document.getElementById('li-pass').value = '';
    showAlert('login-alert', '已退出', 'info');
  });
}

function oauth(p){
  post('/api/org/oauth/url', {provider: p}).then(({data}) => {
    showAlert('login-alert', (data && data.msg) || '暂未开放', 'info');
  });
}

/* ── 注册 ── */
let hintTimer = null;
document.getElementById('rg-name').addEventListener('input', function(){
  const name = this.value.trim();
  const userEl = document.getElementById('rg-user');
  const hintEl = document.getElementById('rg-user-hint');
  clearTimeout(hintTimer);
  if (!name) {
    hintEl.className = 'hint';
    hintEl.textContent = '3–32 位，字母开头，可含数字 _ . -';
    return;
  }
  hintTimer = setTimeout(() => {
    get('/api/org/username-hint?name=' + encodeURIComponent(name)).then(({data}) => {
      if (!data || !data.hint) return;
      if (!userEl.value.trim()) {
        userEl.value = data.hint;
        hintEl.className = data.taken ? 'hint err' : 'hint okc';
        hintEl.textContent = data.taken
          ? '建议 ' + data.hint + '（已被占用，提交时会自动加后缀）'
          : '建议用户名 ' + data.hint + '，可自行修改';
      }
    }).catch(()=>{});
  }, 380);
});

document.getElementById('rg-pass').addEventListener('input', function(){
  const v = this.value;
  let s = 0;
  if (v.length >= 8) s++;
  if (/[a-zA-Z]/.test(v) && /\d/.test(v)) s++;
  if (v.length >= 12) s++;
  if (/[^a-zA-Z0-9]/.test(v)) s++;
  const bars = document.getElementById('rg-meter').children;
  for (let i = 0; i < 4; i++) {
    bars[i].className = i < s ? ('s' + Math.min(s, 4)) : '';
  }
});

function doRegister(){
  const g = id => document.getElementById(id).value.trim();
  const name = g('rg-name'), user = g('rg-user'), phone = g('rg-phone'),
        email = g('rg-email'), pass = document.getElementById('rg-pass').value,
        pass2 = document.getElementById('rg-pass2').value;

  if (!name) return showAlert('reg-alert', '请填真实姓名', 'err');
  if (!phone && !email) return showAlert('reg-alert', '手机号和邮箱至少填一个', 'err');
  if (pass.length < 8) return showAlert('reg-alert', '密码至少 8 位', 'err');
  if (pass !== pass2) return showAlert('reg-alert', '两次输入的密码不一致', 'err');

  const btn = document.getElementById('rg-btn');
  btn.disabled = true;
  btn.innerHTML = '<span class="spin"></span>提交中…';
  showAlert('reg-alert', '', '');

  post('/api/org/register', {
    display_name: name, username: user, phone: phone, email: email,
    password: pass, password2: pass2,
    company: g('rg-company'), job_title: g('rg-title')
  }).then(({status, data}) => {
    btn.disabled = false;
    btn.textContent = '提交注册，等待审核';
    if (data && data.ok) {
      state.ticket = data.ticket || '';
      state.username = data.username || '';
      document.getElementById('rg-ticket').textContent = state.ticket || '—';
      document.getElementById('rg-myname').textContent = state.username || '—';
      document.getElementById('reg-form').hidden = true;
      document.getElementById('reg-done').hidden = false;
      try { localStorage.setItem('rb_ticket', state.ticket); } catch(e){}
    } else {
      showAlert('reg-alert', (data && data.msg) || '提交失败，请重试', 'err');
    }
  }).catch(() => {
    btn.disabled = false;
    btn.textContent = '提交注册，等待审核';
    showAlert('reg-alert', '网络异常，请稍后重试', 'err');
  });
}

function checkStatus(){
  const t = state.ticket || (function(){ try { return localStorage.getItem('rb_ticket') || ''; } catch(e){ return ''; } })();
  if (!t) return;
  get('/api/org/request/' + encodeURIComponent(t)).then(({data}) => {
    const el = document.getElementById('rg-progress');
    if (!data || !data.ok) { el.textContent = '查不到这个提交码'; return; }
    const n = data.approved_count || 0, tot = data.required_count || 3;
    if (data.status === 'approved') {
      el.className = 'hint okc';
      el.textContent = '✓ 已通过审核，现在可以登录了';
      document.querySelectorAll('#reg-done .steps .st').forEach((s,i)=>{ s.className = 'st' + (i<3?' done':''); });
    } else if (data.status === 'rejected') {
      el.className = 'hint err';
      el.textContent = '✗ 未通过' + (data.reject_reason ? '：' + data.reject_reason : '') + '，请联系助教';
    } else {
      el.className = 'hint';
      el.textContent = '审核中：已通过 ' + n + ' / ' + tot + ' 位审核人';
    }
  }).catch(()=>{});
}

/* ── 身份落地：扫哪个码就进哪个身份的注册/登录页 ── */
const ROLE_CFG = {
  student:  { label: 'FDE 学员',        tab: 'login', reg: true,
              hint: '已开通账号直接登录；首次参课请点「注册新账号」提交申请，审核通过即可使用。' },
  ta:       { label: 'FDE 助教',        tab: 'login', reg: false,
              hint: '助教账号由管理员开通，不开放自助注册；忘记密码请联系管理员重置，重置后首次登录需改密。' },
  official: { label: '腾讯云官方人员',  tab: 'login', reg: false,
              hint: '账号由管理员预开通，不开放自助注册；首次登录必须修改初始密码，忘记密码请联系管理员重置。' },
  site:     { label: '场地工作人员',    tab: 'reg',   reg: true,
              hint: '场地账号请使用「场地工作人员注册」码自助开通，开通后即可进入工作台。' }
};

function landingRole(){
  const q = new URLSearchParams(location.search);
  return String(q.get('role') || q.get('as') || '').trim().toLowerCase();
}

function applyRoleLanding(){
  const code = landingRole();
  const cfg = ROLE_CFG[code];
  if (!cfg) return '';
  const bar = document.getElementById('rolebar');
  if (bar) {
    bar.className = 'alert on info';
    bar.hidden = false;
    bar.innerHTML = '<b>' + cfg.label + '</b> · ' + cfg.hint;
  }
  document.title = cfg.label + '登录 · 账号中心';
  const brand = document.querySelector('.brand .t2');
  if (brand) brand.textContent = '账号中心 · ' + cfg.label;
  const tabReg = document.getElementById('tab-reg');
  if (tabReg && !cfg.reg) tabReg.style.display = 'none';
  if (!cfg.reg) document.querySelectorAll('#pane-login .foot').forEach(x => x.style.display = 'none');
  if (cfg.tab === 'reg' && cfg.reg) switchTab('reg');
  return code;
}

/* ── 进入页面先看有没有已登录 ── */
(function boot(){
  applyRoleLanding();
  get('/api/org/whoami').then(({data}) => {
    if (data && data.user && !data.guest) renderUser();
  }).catch(()=>{});
  const q = new URLSearchParams(location.search);
  if (q.get('tab') === 'reg') switchTab('reg');
  document.getElementById('li-pass').addEventListener('keydown', e => {
    if (e.key === 'Enter') doLogin();
  });
  document.getElementById('rg-pass2').addEventListener('keydown', e => {
    if (e.key === 'Enter') doRegister();
  });
})();
