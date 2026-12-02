/* 聊食有方 · 前端应用（原生 JS，无构建步骤） */
'use strict';

const BUILD = '2026-12-02 09:50 · 骑手端';

/* ============================================================ 状态与工具 */
const S = {
  meta: null, settings: null, user: null, profile: null,
  plan: null, review: null, orders: [], report: null, checkins: [],
  coach: [], quiz: { questions: [], i: 0, answers: {} },
  login: { role: 'student', mode: 'login' },
  week: 1, merchant: { tab: 'queue', stats: null, orders: [], dishes: [] },
  rider: { tab: 'available', stats: null, available: [], active: [], done: [] },
  timer: null, busy: false, ai: { available: false },
  enter: new Set(), rk: '',
};

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const num = (v, d = 0) => (v === null || v === undefined || v === '' ? '—' : Number(v).toFixed(d).replace(/\.0$/, ''));
const MEALS = ['早餐', '午餐', '晚餐'];
const STATUS = {
  pending: ['待接单', 'warn'], accepted: ['已接单', 'blue'], cooking: ['制作中', 'purple'],
  ready: ['待骑手接单', 'brand'], rider_taken: ['骑手已接单', 'blue'],
  picked: ['配送中', 'purple'], done: ['已送达', 'ok'], cancelled: ['已取消', 'bad'],
};

/* 配送楼栋下拉：按学苑 / 紫藤分组，来自 /api/meta */
function dormOptions(selected) {
  const groups = (S.meta && S.meta.dorm_groups) || [];
  return groups.map((g) => `<optgroup label="${esc(g.zone)}">${g.buildings.map((b) =>
    `<option value="${esc(b)}" ${b === selected ? 'selected' : ''}>${esc(b)}</option>`).join('')}</optgroup>`).join('');
}
function riderOf(o) {
  if (!o || !o.rider_name) return '';
  return o.rider_name + (o.rider_phone ? ' · 尾号 ' + o.rider_phone : '');
}
function defaultBuilding() {
  const bs = (S.meta && S.meta.dorm_buildings) || [];
  const d = (S.user && S.user.dorm) || '';
  return bs.find((b) => d.indexOf(b) === 0) || bs[0] || '';
}
function lastRoom() {
  const o = (S.orders || []).find((x) => x.room);
  return o ? o.room : '';
}

async function api(path, body, method) {
  const opt = { method: method || (body !== undefined ? 'POST' : 'GET'), headers: {}, credentials: 'same-origin' };
  if (body !== undefined) { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
  const r = await fetch(path, opt);
  let data = {};
  try { data = await r.json(); } catch (e) { /* ignore */ }
  if (!r.ok || data.ok === false) {
    const err = new Error(data.error || ('请求失败（HTTP ' + r.status + '）'));
    err.status = r.status; throw err;
  }
  return data;
}
async function tryApi(path, body, method) { try { return await api(path, body, method); } catch (e) { return null; } }

function toast(msg, type = '') {
  const root = $('#toast-root');
  const el = document.createElement('div');
  el.className = 'toast ' + type;
  el.innerHTML = '<span></span><i class="tbar"></i>';
  el.firstChild.textContent = msg;
  root.appendChild(el);
  setTimeout(() => { el.style.opacity = '0'; el.style.transform = 'translate(-50%,8px)'; el.style.transition = '.25s ease'; }, 2400);
  setTimeout(() => el.remove(), 2800);
}
function closeModal() { $('#modal-root').innerHTML = ''; }
function openModal({ title, sub, body, foot, wide }) {
  $('#modal-root').innerHTML = `
    <div class="modal-mask" data-close="1">
      <div class="modal" style="${wide ? 'max-width:760px' : ''}">
        <div class="modal-h"><div><h3>${esc(title)}</h3>${sub ? `<div class="tiny muted">${esc(sub)}</div>` : ''}</div>
          <div class="grow"></div><button class="btn btn-ghost btn-sm" data-act="modal-close">✕</button></div>
        <div class="modal-b">${body}</div>
        ${foot ? `<div class="modal-f">${foot}</div>` : ''}
      </div>
    </div>`;
}
function ringHtml(score) {
  return `<div class="ring-wrap"><div class="ring" style="--v:${Math.max(0, Math.min(100, score || 0))}"></div><b>${num(score)}</b></div>`;
}
function statusChip(st) {
  const [label, tone] = STATUS[st] || [st, ''];
  return `<span class="chip ${tone}">${esc(label)}</span>`;
}
function startTimer(fn, ms) { clearInterval(S.timer); S.timer = setInterval(fn, ms); }
function stopTimer() { clearInterval(S.timer); S.timer = null; }

/* ============================================================ 动效引擎
   原则：不改变业务逻辑，所有动画都可以被 prefers-reduced-motion 关掉。
   - markEnter: 首次进入某页时给容器加 .enter，触发 CSS 错峰入场；定时刷新不重播
   - decorate: 补光斑/光球、数字滚动、环形进度；MutationObserver 兜住动态插入的节点
   ============================================================ */
const REDUCED = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
const easeOutCubic = (t) => 1 - Math.pow(1 - t, 3);
const inEnter = (el) => !!(el && el.closest && el.closest('.enter'));

function markEnter(el, key) {
  if (!el) return;
  if (!(S.enter instanceof Set)) S.enter = new Set();
  if (!S.enter.has(key)) { S.enter.add(key); el.classList.add('enter'); }
  decorate(el);
}

/* 登录页 / Hero：光标跟随光斑 + 漂浮光球 */
function enhanceSurface(el) {
  if (el.dataset.mt) return;
  el.dataset.mt = '1';
  const spot = document.createElement('div'); spot.className = 'mt-spot';
  el.appendChild(spot);
  const n = el.classList.contains('login-left') ? 3 : 2;
  for (let i = 1; i <= n; i += 1) {
    const o = document.createElement('i'); o.className = 'mt-orb o' + i; el.appendChild(o);
  }
  if (REDUCED) return;
  el.addEventListener('pointermove', (e) => {
    const r = el.getBoundingClientRect();
    el.style.setProperty('--mx', (((e.clientX - r.left) / r.width) * 100).toFixed(1) + '%');
    el.style.setProperty('--my', (((e.clientY - r.top) / r.height) * 100).toFixed(1) + '%');
  });
  el.addEventListener('pointerleave', () => {
    el.style.setProperty('--mx', '50%'); el.style.setProperty('--my', '42%');
  });
}

/* 数字滚动：保留 ¥ / % / 单位等前后缀 */
function animateCount(el) {
  if (el.dataset.mtCnt) return;
  el.dataset.mtCnt = '1';
  const node = el.firstChild;
  if (!node || node.nodeType !== 3) return;
  const raw = node.nodeValue || '';
  const m = raw.match(/-?\d+(?:\.\d+)?/);
  if (!m) return;
  const target = Number(m[0]);
  if (!isFinite(target) || target === 0) return;
  const dec = (m[0].split('.')[1] || '').length;
  const pre = raw.slice(0, m.index), suf = raw.slice(m.index + m[0].length);
  const fmt = (v) => pre + (dec ? v.toFixed(dec) : String(Math.round(v))) + suf;
  if (REDUCED) return;
  const dur = 780 + Math.min(520, Math.abs(target) * 1.5);
  const t0 = performance.now();
  const tick = (now) => {
    const t = Math.min(1, (now - t0) / dur);
    node.nodeValue = fmt(target * easeOutCubic(t));
    if (t < 1 && node.isConnected) requestAnimationFrame(tick);
    else node.nodeValue = fmt(target);
  };
  node.nodeValue = fmt(0);
  requestAnimationFrame(tick);
}

/* 环形体质分：逐帧写入 --v，让 conic-gradient 从 0 转到目标值 */
function animateRing(el) {
  if (el.dataset.mtRing) return;
  el.dataset.mtRing = '1';
  const target = Number(el.style.getPropertyValue('--v')) || 0;
  if (REDUCED || !target) return;
  const dur = 1000, t0 = performance.now();
  el.style.setProperty('--v', '0');
  const tick = (now) => {
    const t = Math.min(1, (now - t0) / dur);
    el.style.setProperty('--v', (target * easeOutCubic(t)).toFixed(1));
    if (t < 1 && el.isConnected) requestAnimationFrame(tick);
    else el.style.setProperty('--v', target);
  };
  requestAnimationFrame(tick);
}

const COUNT_SEL = '.hero-stats b,.rep-card .v,.mstat .v,.ring-wrap b,.meal-tot b';
function decorate(scope) {
  const root = scope || document;
  if (!root.querySelectorAll) return;
  root.querySelectorAll('.login-left,.hero-main').forEach(enhanceSurface);
  root.querySelectorAll('.ai-body[data-type]').forEach((el) => { if (!el.dataset.mtType) typeOut(el); });
  if (REDUCED) return;
  root.querySelectorAll(COUNT_SEL).forEach((el) => { if (inEnter(el)) animateCount(el); });
  root.querySelectorAll('.ring').forEach((el) => { if (inEnter(el)) animateRing(el); });
}

/* AI 点评：逐字打出（只在刚生成时播放一次） */
function typeOut(el) {
  const full = el.textContent || '';
  el.dataset.mtType = '1';
  if (REDUCED || !full) return;
  el.classList.add('typing');
  el.textContent = '';
  let i = 0;
  const chunk = Math.max(1, Math.round(full.length / 200));
  const step = () => {
    if (!el.isConnected) { el.classList.remove('typing'); return; }
    i += chunk;
    el.textContent = full.slice(0, i);
    if (i < full.length) setTimeout(step, 16);
    else { el.classList.remove('typing'); el.textContent = full; }
  };
  setTimeout(step, 140);
}

/* 点击水波纹 */
function bindRipple() {
  document.addEventListener('pointerdown', (e) => {
    if (REDUCED || !e.target.closest) return;
    const b = e.target.closest('.btn');
    if (!b || b.disabled) return;
    const r = b.getBoundingClientRect();
    const d = Math.max(r.width, r.height) * 2.2;
    const s = document.createElement('span');
    s.className = 'rip';
    s.style.width = s.style.height = d + 'px';
    s.style.left = (e.clientX - r.left - d / 2) + 'px';
    s.style.top = (e.clientY - r.top - d / 2) + 'px';
    b.appendChild(s);
    setTimeout(() => s.remove(), 700);
  }, true);
}

/* 下单 / 打卡成功时的彩带 */
function confetti(cx, cy, n) {
  if (REDUCED) return;
  const x = cx == null ? window.innerWidth / 2 : cx;
  const y = cy == null ? window.innerHeight * 0.26 : cy;
  const host = document.createElement('div');
  host.className = 'confetti-host';
  document.body.appendChild(host);
  const colors = ['#c05621', '#e0a84e', '#f0a566', '#2f7d4f', '#4f66b8', '#e8c9a6', '#7d4ba8'];
  const total = n || 30;
  for (let i = 0; i < total; i += 1) {
    const s = document.createElement('i');
    const ang = (i / total) * Math.PI * 2 + Math.random() * 0.5;
    const dist = 70 + Math.random() * 190;
    s.style.setProperty('--dx', (Math.cos(ang) * dist).toFixed(0) + 'px');
    s.style.setProperty('--dy', (Math.sin(ang) * dist - 60).toFixed(0) + 'px');
    s.style.setProperty('--rot', (Math.random() * 720 - 360).toFixed(0) + 'deg');
    s.style.left = x + 'px';
    s.style.top = y + 'px';
    s.style.background = colors[i % colors.length];
    s.style.animationDelay = (Math.random() * 0.1).toFixed(2) + 's';
    if (Math.random() > 0.6) s.style.borderRadius = '50%';
    host.appendChild(s);
  }
  setTimeout(() => host.remove(), 2000);
}

/* AI 生成中：把内容区换成跳动的小圆点 */
function setThinking(btn) {
  const card = btn && btn.closest ? btn.closest('.ai-card') : null;
  if (!card) return;
  const body = card.querySelector('.ai-body');
  if (body) body.innerHTML = '<span class="dots"><i></i><i></i><i></i></span>';
}

function initMotion() {
  if (window.__mtInit) return;
  window.__mtInit = 1;
  bindRipple();
  let raf = 0;
  const obs = new MutationObserver(() => {
    if (raf) return;
    raf = requestAnimationFrame(() => { raf = 0; decorate(document); });
  });
  const root = $('#root');
  if (root) obs.observe(root, { childList: true, subtree: true });
  decorate(document);
}

/* ============================================================ 路由 */
function go(hash) {
  if (location.hash === hash) render();
  else location.hash = hash;
}
window.addEventListener('hashchange', render);

function currentRoute() {
  const h = (location.hash || '#/login').replace(/^#/, '');
  const parts = h.split('/').filter(Boolean);
  return { page: parts[0] || 'login', sub: parts[1] || '' };
}

async function render() {
  stopTimer();
  const r = currentRoute();

  /* 路由切换时重置入场动画记录：换页重新播放，页内刷新不重播 */
  const rk = r.page + '/' + r.sub;
  if (S.rk !== rk) { S.rk = rk; S.enter = new Set(); }

  if (!S.user && r.page !== 'login') { location.hash = '#/login'; return; }
  if (S.user && r.page === 'login') {
    if (S.user.role === 'merchant') location.hash = '#/merchant';
    else if (S.user.role === 'rider') location.hash = '#/rider';
    else location.hash = S.profile ? '#/app/plan' : '#/quiz';
    return;
  }
  if (!S.user) return renderLogin();

  if (S.user.role === 'merchant') return renderMerchant();
  if (S.user.role === 'rider') return renderRider();

  if (!S.profile && r.page !== 'quiz') { location.hash = '#/quiz'; return; }
  if (r.page === 'quiz') return renderQuiz();

  const sub = r.sub || 'plan';
  return renderStudentShell(sub);
}

/* ============================================================ 登录 */
function renderLogin() {
  const meta = S.meta || { canteens: [], demo_students: [], demo_merchants: [] };
  const demo = S.login.role === 'merchant' ? (meta.demo_merchants || [])
    : (S.login.role === 'rider' ? (meta.demo_riders || []) : (meta.demo_students || []));
  const isReg = S.login.mode === 'register' && S.login.role === 'student';
  const accountLabel = S.login.role === 'merchant' ? '食堂账号' : (S.login.role === 'rider' ? '骑手账号' : '学号');
  const accountHint = S.login.role === 'merchant' ? '例如 ny001' : (S.login.role === 'rider' ? '例如 rider001' : '例如 20240001');
  $('#root').innerHTML = `
  <div class="login">
    <div class="login-left">
      <div class="login-brand"><span class="logo">食</span><span>聊食有方 <small style="font-weight:400;color:#9d8c79;font-size:11px;margin-left:4px">校园健康智能体</small></span></div>
      <div class="login-hero">
        <div class="kicker">Liaocheng University · Campus Health</div>
        <h1>先测体质，<br>再让 AI 把<em>今天吃什么</em><br>和<em>怎么练</em>算清楚。</h1>
        <p>登录 → 体质检测 → 三餐方案 → 一键下单 → 食堂出餐 → 骑手送到宿舍楼下。方案由三 Agent 协同生成：检索候选、组合求解、11 项营养自检，过程可展开复核。</p>
        <div class="flow">
          <div class="flow-step"><b>01</b><div>体质检测<span>身高体重、活动量、睡眠、目标 → 热量与蛋白目标</span></div></div>
          <div class="flow-step"><b>02</b><div>AI 三餐方案<span>检索 Agent → 搭配 Agent → 评析 Agent，逐餐 11 项自检</span></div></div>
          <div class="flow-step"><b>03</b><div>下单与配送<span>学生选宿舍楼下单，食堂出餐，骑手接单送到楼下</span></div></div>
          <div class="flow-step"><b>04</b><div>四周健身计划<span>按目标与水平生成，动作要领、渐进加量、打卡周报</span></div></div>
        </div>
      </div>
      <div class="login-foot">数据性质：菜品、价格、营养值为按聊大西校区三食堂结构模拟的教学数据，非食堂官方发布。<br>本系统提供饮食与运动建议，不构成医学诊断。</div>
    </div>
    <div class="login-right">
      <div class="login-card">
        <h2>${isReg ? '创建学生账号' : '登录聊食有方'}</h2>
        <p class="lead">${isReg ? '首次使用请填写学号与姓名，密码至少 6 位。' : '学生用学号登录；商家用食堂账号接单出餐；骑手用骑手账号抢单并送到宿舍楼下。'}</p>
        <div class="seg">
          <button class="${S.login.role === 'student' ? 'on' : ''}" data-act="login-role" data-role="student">学生端</button>
          <button class="${S.login.role === 'merchant' ? 'on' : ''}" data-act="login-role" data-role="merchant">商家端</button>
          <button class="${S.login.role === 'rider' ? 'on' : ''}" data-act="login-role" data-role="rider">骑手端</button>
        </div>
        <form id="login-form" class="col gap-12">
          <div class="field"><label>${accountLabel}</label>
            <input class="input" id="f-sid" autocomplete="username" placeholder="${accountHint}"></div>
          ${isReg ? `<div class="field"><label>姓名</label><input class="input" id="f-name" placeholder="例如 李同学"></div>
          <div class="field"><label>宿舍楼（选填，配送用）</label><select class="input" id="f-dorm">${dormOptions()}</select></div>` : ''}
          <div class="field"><label>密码</label><input class="input" id="f-pwd" type="password" autocomplete="current-password" placeholder="演示密码 123456"></div>
          <button class="btn btn-primary btn-lg btn-block" type="submit" id="login-btn">${isReg ? '注册并登录' : '登 录'}</button>
        </form>
        <div class="alert err hidden" id="login-err"></div>
        ${S.login.role === 'student' ? `<div class="form-note">${isReg ? '已有账号？<button class="btn btn-ghost btn-sm" data-act="login-mode" data-mode="login">返回登录</button>' : '没有账号？<button class="btn btn-ghost btn-sm" data-act="login-mode" data-mode="register">用学号注册</button>'}</div>` : ''}
        ${demo.length ? `<div class="demo-box"><div class="cap">演示账号（点击自动填入）</div><div class="demo-chips">
          ${demo.map((d) => `<button class="demo-chip" data-act="fill-demo" data-sid="${esc(d.sid)}">${esc(d.sid)} · ${esc(d.name)}</button>`).join('')}
          <span class="demo-chip" style="border-style:dashed">密码 123456</span>
        </div></div>` : ''}
        <div class="row" style="justify-content:space-between;margin-top:16px">
          <button class="btn btn-ghost btn-sm" data-act="open-settings">⚙ 大模型设置 ${S.ai && S.ai.available ? '<span class="tag ok">已配置</span>' : '<span class="tag">规则模式</span>'}</button>
          <span class="tiny muted">v2.0 · 本地运行</span>
        </div>
      </div>
    </div>
  </div>`;

  $('#login-form').addEventListener('submit', loginSubmit);
  $$('[data-act="login-role"]').forEach((b) => b.addEventListener('click', () => {
    S.login.role = b.dataset.role; S.login.mode = 'login'; renderLogin();
  }));
  $$('[data-act="login-mode"]').forEach((b) => b.addEventListener('click', () => {
    S.login.mode = b.dataset.mode; renderLogin();
    setTimeout(() => $('#f-sid') && $('#f-sid').focus(), 0);
  }));
  $$('[data-act="fill-demo"]').forEach((b) => b.addEventListener('click', () => {
    if ($('#f-sid')) $('#f-sid').value = b.dataset.sid;
    if ($('#f-pwd')) $('#f-pwd').value = '123456';
  }));
  const s = $('#f-sid'); if (s) s.focus();
  markEnter($('.login'), 'login');
}

async function loginSubmit(e) {
  e.preventDefault();
  const btn = $('#login-btn'); const errBox = $('#login-err');
  const sid = $('#f-sid').value.trim(); const pwd = $('#f-pwd').value;
  if (!sid || !pwd) { errBox.textContent = '请填写账号和密码'; errBox.classList.remove('hidden'); return; }
  const isReg = S.login.mode === 'register' && S.login.role === 'student';
  btn.disabled = true; btn.textContent = '处理中…';
  try {
    const payload = { sid, password: pwd };
    if (isReg) { payload.name = ($('#f-name') || {}).value || ''; payload.dorm = ($('#f-dorm') || {}).value || ''; }
    const d = await api(isReg ? '/api/auth/register' : '/api/auth/login', payload);
    S.user = d.user;
    await afterLogin();
  } catch (err) {
    errBox.textContent = err.message; errBox.classList.remove('hidden');
    btn.disabled = false; btn.textContent = isReg ? '注册并登录' : '登 录';
  }
}

async function afterLogin() {
  const me = await api('/api/me');
  S.user = me.user; S.profile = me.profile || null;
  const od = await tryApi('/api/orders');
  S.orders = od ? (od.orders || []) : [];
  S.review = null;
  if (S.user.role === 'merchant') { await loadMerchant(); go('#/merchant'); return; }
  if (S.user.role === 'rider') { await loadRider(); go('#/rider'); return; }
  await loadPlan();
  go(S.profile ? '#/app/plan' : '#/quiz');
}

async function loadPlan() {
  const d = await tryApi('/api/plan/latest');
  S.plan = d ? d.plan : null;
  if (S.plan) S.review = null;
}

/* ============================================================ 体质问卷 */
function renderQuiz() {
  const qs = S.quiz.questions;
  if (!qs.length) { loadQuiz(); return; }
  const i = Math.min(S.quiz.i, qs.length - 1);
  const q = qs[i];
  const answers = S.quiz.answers;
  const val = answers[q.id];
  let control = '';
  if (q.type === 'single') {
    control = `<div class="opts">${q.options.map((o) => `
      <button class="opt ${val === o ? 'on' : ''}" data-act="quiz-opt" data-val="${esc(o)}"><span class="dot"></span>${esc(o)}</button>`).join('')}</div>`;
  } else if (q.type === 'multi') {
    const arr = Array.isArray(val) ? val : [];
    control = `<div class="opts">${q.options.map((o) => `
      <button class="opt ${arr.includes(o) ? 'on' : ''}" data-act="quiz-multi" data-val="${esc(o)}"><span class="dot"></span>${esc(o)}</button>`).join('')}</div>
      <div class="tiny muted mt-8">可多选，没有忌口就直接下一步。</div>`;
  } else if (q.type === 'number') {
    control = `<div class="num-input"><input class="input" id="quiz-num" type="number" inputmode="decimal"
      min="${q.min}" max="${q.max}" value="${val ?? ''}" placeholder="${esc(q.hint || '')}"><span class="unit">${esc(q.unit || '')}</span></div>`;
  } else {
    control = `<input class="input" id="quiz-text" value="${esc(val || '')}" placeholder="${esc(q.hint || '')}" maxlength="40">`;
  }
  const pct = Math.round(((i + 1) / qs.length) * 100);
  $('#root').innerHTML = `
  <div class="view quiz-view" style="max-width:820px">
    <div class="row mb-16">
      <button class="btn btn-ghost btn-sm" data-act="logout">← 退出</button>
      <div class="grow"></div>
      <div class="tiny muted">体质检测 · 预计 2 分钟</div>
    </div>
    <div class="quiz-top">
      <span class="tiny muted">${i + 1} / ${qs.length}</span>
      <div class="progress"><i style="width:${pct}%"></i></div>
      <span class="tiny muted">${pct}%</span>
    </div>
    <div class="card quiz-card">
      <div class="qno">QUESTION ${String(i + 1).padStart(2, '0')}</div>
      <h2>${esc(q.q)}</h2>
      <div class="qhint">${esc(q.hint || (q.type === 'multi' ? '可多选' : '选择最符合的一项'))}</div>
      ${control}
      <div class="quiz-nav">
        <button class="btn btn-ghost" data-act="quiz-prev" ${i === 0 ? 'disabled' : ''}>上一步</button>
        <div class="grow"></div>
        <button class="btn btn-ghost btn-sm" data-act="quiz-demo">使用演示答案快速体验</button>
        ${i === qs.length - 1
          ? '<button class="btn btn-primary btn-lg" data-act="quiz-submit">完成检测，生成方案 →</button>'
          : '<button class="btn btn-primary" data-act="quiz-next">下一步 →</button>'}
      </div>
    </div>
    <div class="tiny muted mt-16 center">结果仅用于饮食与运动建议，不构成医学诊断。</div>
  </div>`;

  const inp = $('#quiz-num') || $('#quiz-text');
  if (inp) {
    inp.focus();
    inp.addEventListener('keydown', (e) => { if (e.key === 'Enter') quizNext(); });
    if (q.type === 'number') inp.addEventListener('input', () => { S.quiz.answers[q.id] = inp.value; });
    else inp.addEventListener('input', () => { S.quiz.answers[q.id] = inp.value; });
  }
  markEnter($('#root .view'), 'quiz-' + i);
}

async function loadQuiz() {
  const d = await tryApi('/api/quiz');
  if (!d) return toast('问卷加载失败，请刷新重试', 'err');
  S.quiz.questions = d.questions;
  if (S.profile && S.profile._answers) S.quiz.answers = { ...S.profile._answers };
  renderQuiz();
}

function quizNext() {
  const qs = S.quiz.questions; const q = qs[S.quiz.i];
  if (q.type === 'number') {
    const v = ($('#quiz-num') || {}).value;
    const n = Number(v);
    if (!v || Number.isNaN(n) || n < q.min || n > q.max) return toast(`请填写 ${q.min}–${q.max} 之间的数字`, 'err');
    S.quiz.answers[q.id] = String(n);
  } else if (q.type === 'text') {
    const v = ($('#quiz-text') || {}).value || '';
    S.quiz.answers[q.id] = v.trim();
  } else if (q.type === 'single' && !S.quiz.answers[q.id]) {
    return toast('请先选择一个选项', 'err');
  }
  if (S.quiz.i >= qs.length - 1) return quizSubmit();
  S.quiz.i += 1; renderQuiz();
}

async function quizSubmit() {
  const answers = { ...S.quiz.answers };
  const qs = S.quiz.questions;
  for (const q of qs) {
    if (q.type === 'multi') { if (!Array.isArray(answers[q.id])) answers[q.id] = []; continue; }
    if (answers[q.id] === undefined || answers[q.id] === '') return toast(`还有问题没答：${q.q}`, 'err');
  }
  $('#root').innerHTML = `<div class="view center" style="max-width:560px;padding-top:12vh">
    <div class="spinner" style="width:34px;height:34px;border-width:3px"></div>
    <h2 class="mt-20">正在评估体质并生成三餐方案…</h2>
    <p class="muted mt-8">检索候选菜品 → 组合求解 → 11 项营养自检 → 排四周训练计划</p>
  </div>`;
  try {
    const d = await api('/api/profile', { answers });
    S.profile = d.profile;
    const p = await api('/api/plan/generate', {});
    S.plan = p.plan; S.review = null;
    toast('体质档案已生成，方案已就绪', 'ok');
    go('#/app/plan');
  } catch (err) {
    toast(err.message, 'err');
    go('#/quiz');
  }
}

/* ============================================================ 学生端壳 */
function renderStudentShell(sub) {
  if (sub === 'fitness') return routeFitness();
  if (sub === 'orders') return routeOrders();
  if (sub === 'profile') return renderProfile();
  return renderPlan();
}

function shell(page, title, crumb, content, opts = {}) {
  const pending = (S.orders || []).filter((o) => !['done', 'cancelled'].includes(o.status)).length;
  const nav = [
    ['plan', '方', '今日方案', ''],
    ['fitness', '练', '健身计划', ''],
    ['orders', '单', '我的订单', pending ? `<span class="tag warn" style="margin-left:auto">${pending}</span>` : ''],
    ['profile', '档', '我的档案', ''],
  ];
  $('#root').innerHTML = `
  <div class="shell">
    <aside class="side">
      <div class="brand"><span class="logo" style="width:30px;height:30px;border-radius:9px;font-size:13px">食</span>
        <span>聊食有方<small>校园健康智能体</small></span></div>
      <nav class="nav">
        ${nav.map(([k, ic, label, extra]) => `<button class="${page === k ? 'on' : ''}" data-act="nav" data-page="${k}"><span class="ic">${ic}</span>${label}${extra}</button>`).join('')}
      </nav>
      <div class="user">
        <div class="nm">${esc(S.user.name)}</div>
        <div class="id">${esc(S.user.sid)} · ${esc(S.user.dorm || '未填宿舍')}</div>
        <div class="act"><button data-act="logout">退出登录</button></div>
      </div>
      <div class="side-note">数据为教学模拟数据<br>${S.ai && S.ai.available ? '大模型已接入' : '当前为规则引擎'}</div>
    </aside>
    <div class="main">
      <div class="topbar">
        <div><h2>${esc(title)}</h2><div class="crumb">${esc(crumb)}</div></div>
        <div class="grow"></div>
        <div class="meta">
          ${opts.extra || ''}
          <button class="btn btn-ghost btn-sm" data-act="open-settings">⚙ 模型</button>
        </div>
      </div>
      <div class="view ${opts.wide ? 'view-wide' : ''}">${content}</div>
    </div>
  </div>`;
  markEnter($('#root .view'), page);
}

/* ============================================================ 今日方案 */
function mealCard(meal) {
  const m = (S.plan.meals || {})[meal] || {};
  const label = { 早餐: '早餐', 午餐: '午餐', 晚餐: '晚餐' }[meal];
  if (!m.available) {
    return `<div class="meal" data-meal="${meal}"><div class="meal-h"><span class="mt">${label}</span><div class="grow"></div><span class="chip bad">无解</span></div>
      <div class="meal-b"><div class="tiny muted" style="line-height:1.7">${esc(m.hint || '当前约束下凑不出合格方案')}</div>
      <div class="mt-8"><button class="btn btn-sm" data-act="gen-plan">换个约束重新生成</button></div></div></div>`;
  }
  const dishes = (m.dishes || []).map((d) => `
    <div class="dish"><div class="grow" style="min-width:0">
      <div class="dn">${esc(d.name)} ${d.fried ? '<span class="tag bad">油炸</span>' : ''}</div>
      <div class="dw">${esc(d.canteen)} · ${esc(d.window)}</div></div>
      <div style="text-align:right"><div class="dp">¥${num(d.price, 1)}</div><div class="kn">${num(d.kcal)} kcal · ${num(d.protein, 1)} g 蛋白</div></div>
    </div>`).join('');
  const checks = (m.checks || []).map((c) => `<div class="check-row ${c['结论'] === '达标' ? 'ok' : 'bad'}"><span class="st">${c['结论'] === '达标' ? '✓' : '✕'}</span><span>${esc(c['项'])}</span><span class="muted" style="margin-left:auto">${esc(c['实际'])}</span></div>`).join('');
  const trace = (m.trace || []).map((t) => `<div class="step"><b>${esc(t['步'] || '')}</b><span><b style="color:var(--ink)">${esc(t['工具'] || '')}</b> · ${esc(t['说明'] || '')}<br><span class="muted">${esc(t['产出'] || '')}</span></span></div>`).join('');
  return `<div class="meal" data-meal="${meal}">
    <div class="meal-h"><span class="mt">${label}</span><div class="sub">建议 ${num((S.plan.meals[meal].targets || {}).kcal_lo)}–${num((S.plan.meals[meal].targets || {}).kcal_hi)} kcal</div>
      <div class="grow"></div><span class="badge11">✓ ${m.checks_passed || 0}/${m.checks_total || 0}</span></div>
    <div class="meal-b">
      ${dishes}
      <div class="meal-tot">
        <div>热量<b>${num(m.kcal)}</b></div><div>蛋白<b>${num(m.protein, 1)} g</b></div>
        <div>蔬菜<b>${num(m.veg)} g</b></div><div>合计<b>¥${num(m.price, 1)}</b></div>
      </div>
      ${(m.warnings || []).length ? `<div class="chip warn" style="align-self:flex-start">${esc(m.warnings[0])}</div>` : ''}
      <button class="trace-toggle" data-act="toggle-detail" data-meal="${meal}">查看 11 项自检与 AI 推理过程 ▾</button>
      <div class="hidden" id="detail-${meal}">
        <div class="check-list">${checks}</div>
        <div class="trace">${trace}</div>
        <div class="tiny muted mt-8">原始约束：${esc(m.text || '')}</div>
      </div>
    </div>
    <div class="meal-actions">
      <button class="btn btn-sm" data-act="shuffle" data-meal="${meal}">换一换</button>
      <button class="btn btn-sm btn-primary" data-act="order" data-meal="${meal}">下单</button>
    </div>
  </div>`;
}

function renderPlan() {
  if (!S.plan) {
    shell('plan', '今日方案', '还没有生成方案', `
      <div class="card card-pad center" style="padding:60px 20px">
        <h2 style="font-size:20px">还没有今日方案</h2>
        <p class="muted mt-8">根据你的体质档案生成三餐搭配，或先用一句话告诉 AI 你的需求。</p>
        <div class="row mt-20" style="justify-content:center">
          <button class="btn btn-primary" data-act="gen-plan">生成今日方案</button>
        </div>
        <div class="tiny muted mt-16">${S.ai.available ? '当前已接入大模型，可使用一句话点餐' : '当前未配置大模型，使用内置规则引擎'}</div>
      </div>`, { extra: aiChip() });
    return;
  }
  const p = S.plan.profile || S.profile || {};
  const totalKcal = MEALS.reduce((s, m) => s + (((S.plan.meals || {})[m] || {}).kcal || 0), 0);
  const totalPrice = MEALS.reduce((s, m) => s + (((S.plan.meals || {})[m] || {}).price || 0), 0);
  const totalProtein = MEALS.reduce((s, m) => s + (((S.plan.meals || {})[m] || {}).protein || 0), 0);
  const kcalGap = Math.max(0, Math.round((p.kcal_target || 0) - totalKcal));
  const proGap = Math.max(0, Math.round((p.protein_target || 0) - totalProtein));
  const gapText = kcalGap > 120 || proGap > 8
    ? `还差约 ${kcalGap} kcal · ${proGap} g 蛋白<br><span class="tiny muted">建议加餐：无糖酸奶 200 g + 水煮蛋 1 个（约 180 kcal / 13 g 蛋白）</span>`
    : '三餐已基本覆盖每日目标';
  const aiBlock = S.review
    ? `<div class="ai-card"><div class="ai-h"><span class="ai-ic">AI</span><b>营养师点评</b>
        <span class="tag ${S.review.source === 'llm' ? 'purple' : 'blue'}">${S.review.source === 'llm' ? '大模型 · ' + esc(S.review.model || '') : '规则引擎'}</span></div>
        <div class="ai-body"${S.review.fresh ? ' data-type="1"' : ''}>${esc(S.review.text)}</div>
        <div class="ai-foot"><button class="btn btn-ghost btn-sm" data-act="review">重新生成点评</button>
        ${S.review.error ? `<span class="tiny muted">大模型调用失败：${esc(S.review.error)}，已回退规则</span>` : ''}</div></div>`
    : `<div class="ai-card"><div class="ai-h"><span class="ai-ic">AI</span><b>营养师点评</b>
        <span class="tag ${S.ai.available ? 'purple' : 'blue'}">${S.ai.available ? '可用大模型' : '规则引擎'}</span></div>
        <div class="ai-body muted">让 AI 用一段话解释这份方案：优点是什么、哪里最需要调整、今天先做什么。</div>
        <div class="ai-foot"><button class="btn btn-soft btn-sm" data-act="review">生成点评</button></div></div>`;

  const content = `
    <div class="hero">
      <div class="hero-main">
        <div class="k">TODAY · ${esc(S.plan.date)} · ${esc(S.plan.canteen)}</div>
        <h1>${esc(p.goal || S.plan.goal)}计划已就绪，<em>照着吃就行</em>。</h1>
        <p>今日三餐由三 Agent 协同生成：先按体质目标检索候选，再组合求解，最后逐餐做 11 项营养自检。每餐都可以换一换或直接下单。</p>
        <div class="hero-stats">
          <div>三餐合计<b>${num(totalKcal)} <small style="font-size:11px">kcal</small></b></div>
          <div>蛋白目标<b>${num(p.protein_target)} <small style="font-size:11px">g</small></b></div>
          <div>三餐花费<b>¥${num(totalPrice, 1)}</b></div>
          <div>方案自检<b>${MEALS.map((m) => ((S.plan.meals || {})[m] || {}).checks_passed || 0).join(' / ')}</b></div>
        </div>
        <div class="hero-flow">
          <div class="hf"><b>检索 Agent</b><span>按体质目标筛候选</span></div><i class="hf-line"></i>
          <div class="hf"><b>搭配 Agent</b><span>组合求解凑三餐</span></div><i class="hf-line"></i>
          <div class="hf"><b>评析 Agent</b><span>11 项营养自检</span></div><i class="hf-line"></i>
          <div class="hf"><b>计划 Agent</b><span>四周训练·可打卡</span></div>
        </div>
      </div>
      <div class="hero-side">
        <div class="score-card">${ringHtml(p.score)}<div><div class="lbl">体质分 · ${esc(p.score_level || '')}</div><div class="val">${esc(p.constitution || '')}倾向</div><div class="tiny muted">BMI ${num(p.bmi, 1)} · ${esc(p.bmi_level || '')}</div></div></div>
        <div class="mini-card"><div class="k">每日目标</div><div class="v">${num(p.kcal_target)} kcal · 蛋白 ${num(p.protein_target)} g</div></div>
        <div class="mini-card"><div class="k">与目标差额</div><div class="v" style="font-size:13px;line-height:1.6">${gapText}</div></div>
        <div class="mini-card"><div class="k">当前模式</div><div class="v">${S.ai.available ? '大模型 + 规则双引擎' : '规则引擎（可配置大模型）'}</div></div>
      </div>
    </div>
    ${aiBlock}
    <div class="card card-pad mb-16" style="display:flex;gap:12px;align-items:center;flex-wrap:wrap">
      <div style="flex:1;min-width:240px">
        <div class="row gap-8"><b style="font-size:13.5px">一句话点餐</b><span class="tag ${S.ai.available ? 'purple' : 'blue'}">${S.ai.available ? '大模型解析' : '规则解析'}</span></div>
        <div class="tiny muted mt-4">例如：楠苑午餐预算 12 元，不要辣，想减脂，不吃香菜</div>
      </div>
      <input class="input" id="ai-text" style="flex:1.2;min-width:220px" placeholder="用一句话告诉我这一餐想怎么吃…">
      <button class="btn btn-primary" data-act="ai-plan">${S.ai.available ? 'AI 生成方案' : '生成方案'}</button>
    </div>
    <div class="grid-3" style="align-items:start">${MEALS.map(mealCard).join('')}</div>
    <div class="row mt-20" style="justify-content:space-between;flex-wrap:wrap;gap:10px">
      <div class="tiny muted">方案编号 ${esc(S.plan.id)} · 生成于 ${esc(S.plan.created_at)}</div>
      <button class="btn btn-sm" data-act="gen-plan">重新生成整套方案</button>
    </div>`;

  shell('plan', '今日方案', `${S.plan.canteen} · ${S.plan.goal} · ${S.plan.date}`, content, { extra: aiChip() });
}

function aiChip() {
  return `<span class="chip ${S.ai.available ? 'ok' : ''}" title="BYOK 大模型状态">${S.ai.available ? '● 大模型已接入' : '○ 规则模式'}</span>`;
}

/* ============================================================ 健身计划 */
async function routeFitness() {
  if (!S.plan) {
    shell('fitness', '健身计划', '先完成体质检测', `<div class="card card-pad center" style="padding:60px 20px">
      <h2 style="font-size:20px">还没有训练计划</h2><p class="muted mt-8">先生成今日方案，系统会按你的目标与水平排 4 周计划。</p>
      <div class="mt-20"><button class="btn btn-primary" data-act="gen-plan">生成方案与计划</button></div></div>`, { extra: aiChip() });
    return;
  }
  const rep = await tryApi('/api/fitness/report');
  if (rep) { S.report = rep.report; S.checkins = rep.checkins || []; }
  S.fitToday = await tryApi('/api/fitness/today');
  renderFitness();
}

function fitTodayCard() {
  const ft = S.fitToday || {};
  const fs = ft.session;
  if (!fs) return '';
  const label = ft.mode === 'auto' ? '按饮食自动' : (ft.mode === 'up' ? '加量' : '减量');
  return `<div class="card" style="margin-bottom:16px">
      <div class="card-h"><h3>今日训练 · 按今天的饮食调整</h3>
        <span class="sub">${esc(fs.label || '')} ${esc(fs.title || '')}</span></div>
      <div class="card-b">
        <div class="tiny muted">今日摄入 ${num(ft.intake)} / 目标 ${num(ft.target)} kcal ·
          差值 ${ft.delta > 0 ? '+' : ''}${num(ft.delta)} kcal · 当前：${label}</div>
        <div class="mt-8" style="font-size:13px">${esc(ft.reason || '')}</div>
        <div class="row gap-6 mt-12">
          <button class="btn btn-sm ${ft.mode === 'auto' ? 'btn-primary' : ''}" data-act="fit-today" data-mode="auto">按饮食自动</button>
          <button class="btn btn-sm ${ft.mode === 'up' ? 'btn-primary' : ''}" data-act="fit-today" data-mode="up">加量</button>
          <button class="btn btn-sm ${ft.mode === 'down' ? 'btn-primary' : ''}" data-act="fit-today" data-mode="down">减量</button>
        </div>
        <div class="divider"></div>
        <div class="tiny muted">${esc(fs.type || '')} · ${fs.minutes} 分钟 · ${esc(fs.intensity || '')} · 约 ${fs.kcal} kcal</div>
        ${(fs.blocks || []).map((b) => `<div class="ex"><span class="nm">${esc(b.name)}</span><span class="qty">${b.sets}×${esc(b.amount)}</span></div>`).join('')}
        ${fs.note ? `<div class="tiny muted mt-8">${esc(fs.note)}</div>` : ''}
      </div></div>`;
}

function renderFitness() {
  const f = S.plan.fitness || {};
  const weeks = f.weeks || [];
  const week = weeks.find((w) => w.week === S.week) || weeks[0] || { days: [] };
  const rep = S.report || {};
  const checked = new Set((S.checkins || []).map((c) => `${c.week}-${c.day}`));
  const tabs = weeks.map((w) => `<button class="week-tab ${w.week === week.week ? 'on' : ''}" data-act="week" data-week="${w.week}">第 ${w.week} 周<small>${esc(w.theme.split('·')[0])}</small></button>`).join('');
  const days = (week.days || []).map((d) => {
    const done = checked.has(`${week.week}-${d.day}`);
    if (d.type === '休息') {
      return `<div class="day rest"><div class="day-h"><span class="d">${esc(d.label)}</span><span class="t">休息</span></div>
        <div class="ty">恢复日</div><div class="ex"><span class="nm">${esc(d.note || '睡够 7 小时')}</span></div>
        <div class="ft"><span class="m">不安排训练</span></div></div>`;
    }
    const ex = (d.blocks || []).slice(0, 4).map((b) => `<div class="ex"><span class="nm">${esc(b.name)}</span><span class="qty">${b.sets}×${esc(b.amount)}</span></div>`).join('');
    return `<div class="day ${done ? 'done' : ''}">
      <div class="day-h"><span class="d">${esc(d.label)}</span><div class="grow"></div><span class="t">${esc(d.title)}</span></div>
      <div class="ty">${esc(d.type)} · ${d.minutes} 分钟 · ${esc(d.intensity)} ${done ? '· <span style="color:var(--ok)">已打卡</span>' : ''}</div>
      ${ex}${(d.blocks || []).length > 4 ? `<div class="tiny muted">还有 ${d.blocks.length - 4} 个动作…</div>` : ''}
      <div class="ft"><span class="m">约 ${d.kcal} kcal</span>
        <button class="btn btn-sm" data-act="day-detail" data-week="${week.week}" data-day="${d.day}">详情</button>
        ${done ? '<span class="tag ok">✓</span>' : `<button class="btn btn-sm btn-soft" data-act="checkin" data-week="${week.week}" data-day="${d.day}">打卡</button>`}
      </div></div>`;
  }).join('');

  const advice = (rep.advice || []).map((a) => `<li>${esc(a)}</li>`).join('');
  const guidance = (f.guidance || []).map((g) => `<li>${esc(g)}</li>`).join('');
  const safety = (f.safety || []).map((g) => `<li>${esc(g)}</li>`).join('');
  const coach = S.coach.map((c) => `<div class="ai-card" style="margin:10px 0 0"><div class="ai-h"><span class="ai-ic">AI</span><b>教练回答</b><span class="tag ${c.source === 'llm' ? 'purple' : 'blue'}">${c.source === 'llm' ? '大模型' : '规则'}</span></div><div class="ai-body">${esc(c.text)}</div></div>`).join('');

  const content = `
    ${fitTodayCard()}
    <div class="report">
      <div class="rep-card"><div class="k">完成率</div><div class="v">${num(rep.pct)}<small>%</small></div>
        <div class="rep-bar"><i style="width:${Math.max(0, Math.min(100, Number(rep.pct) || 0))}%"></i></div></div>
      <div class="rep-card"><div class="k">已完成 / 总训练</div><div class="v">${num(rep.done)}<small> / ${num(rep.total)}</small></div></div>
      <div class="rep-card"><div class="k">累计训练</div><div class="v">${num(rep.minutes)}<small> 分钟</small></div></div>
      <div class="rep-card"><div class="k">连续打卡</div><div class="v">${num(rep.streak)}<small> 天</small></div></div>
    </div>
    <div class="row mb-12" style="justify-content:space-between;flex-wrap:wrap;gap:8px">
      <div><b style="font-size:15px">${esc(f.goal || '')} · ${esc(f.level || '')} · 4 周周期</b>
        <div class="tiny muted">每周 ${f.sessions_per_week || 5} 次训练（含主动恢复）· 第 4 周减载 · 周期 ${(f.weeks || []).length} 周</div></div>
      <div class="row gap-6">
        <button class="btn btn-sm" data-act="gen-plan">重新生成计划</button>
      </div>
    </div>
    <div class="week-tabs">${tabs}</div>
    <div class="day-grid">${days}</div>
    <div class="grid-2 mt-20">
      <div class="card"><div class="card-h"><h3>本周执行建议</h3><span class="sub">按打卡数据实时计算</span></div>
        <div class="card-b"><ul class="advice">${advice || '<li>完成第一次打卡后，这里会给出针对性建议。</li>'}</ul>
        <div class="divider"></div><div class="tip-list">${(f.guidance || []).map((g) => `<div class="tip"><i>✓</i><span>${esc(g)}</span></div>`).join('')}</div></div></div>
      <div class="card"><div class="card-h"><h3>安全提示</h3><span class="sub">出现疼痛立即停止</span></div>
        <div class="card-b"><ul class="advice">${safety || '<li>训练前热身 5 分钟，量力而行。</li>'}</ul>
        <div class="divider"></div>
        <div class="field"><label>问教练：动作、饮食、恢复都可以</label>
          <div class="row gap-8"><input class="input" id="coach-q" placeholder="例如：膝盖有点不舒服，今天还能练吗？">
          <button class="btn btn-primary" data-act="coach-ask">提问</button></div></div>
        ${coach}</div></div>
    </div>`;

  shell('fitness', '健身计划', `${esc(f.goal || '')} · ${esc(f.level || '')} · 第 ${week.week} 周`, content, { wide: true, extra: aiChip() });
  const q = $('#coach-q'); if (q) q.addEventListener('keydown', (e) => { if (e.key === 'Enter') coachAsk(); });
}

/* ============================================================ 订单 */
async function routeOrders() {
  const d = await tryApi('/api/orders');
  if (d) S.orders = d.orders || [];
  renderOrders();
}

function stepper(status) {
  const seq = ['pending', 'accepted', 'cooking', 'ready', 'rider_taken', 'picked', 'done'];
  if (status === 'cancelled') return '<div class="chip bad">订单已取消</div>';
  const idx = seq.indexOf(status);
  const labels = { pending: '已下单', accepted: '商家接单', cooking: '制作中', ready: '等待骑手',
    rider_taken: '骑手接单', picked: '配送中', done: '已送达' };
  return `<div class="stepper">${seq.map((s, i) => {
    const done = i < idx || (i === idx && status === 'done');
    return `<div class="step ${done ? 'done' : (i === idx ? 'on' : '')}"><span class="c">${done ? '✓' : i + 1}</span>${labels[s]}</div>
      ${i < seq.length - 1 ? '<span class="step-line"></span>' : ''}`;
  }).join('')}</div>`;
}

function renderOrders() {
  const list = S.orders || [];
  const cards = list.map((o) => {
    const rider = riderOf(o);
    const showCode = ['accepted', 'ready', 'rider_taken', 'picked'].includes(o.status);
    return `
    <div class="order">
      <div class="order-h">
        <span class="oid">${esc(o.id)}</span><span class="chip">${esc(o.meal)}</span>
        ${statusChip(o.status)}
        <div class="grow"></div>
        <span class="tiny muted">含配送 ¥${num(o.delivery_fee, 1)}</span>
        <span class="amt">¥${num(o.total == null ? o.amount : o.total, 1)}</span>
      </div>
      <div class="order-b">
        <div class="addr-line">
          <span class="addr-ic">楼</span>
          <div class="grow"><b>${esc(o.address || '未填写配送地址')}</b>
            <div class="tiny muted">${o.status === 'done' ? '已送达宿舍楼下' : (rider ? '骑手 ' + esc(rider) + ' 正在配送' : '出餐后由骑手送到楼下')}</div></div>
          <span class="tiny muted">${esc(o.canteen)} 出餐</span>
        </div>
        <div class="row gap-6 wrap">${(o.items || []).map((i) => `<span class="oid-chip">${esc(i.name)} · ¥${num(i.price, 1)}</span>`).join('')}</div>
        ${stepper(o.status)}
        ${showCode ? `<div class="row gap-8 mt-8"><span class="tiny muted">取餐码</span><span class="pickup">${esc(o.pickup_code)}</span><span class="tiny muted">送达楼下后凭码取餐 · ${esc(o.phone_tail || '')}${o.phone_tail ? ' 尾号' : ''}</span></div>` : ''}
        ${o.note ? `<div class="tiny muted mt-8">备注：${esc(o.note)}</div>` : ''}
      </div>
      <div class="order-foot">
        <span class="tiny muted">下单 ${esc(o.created_at)}</span>
        <div class="grow"></div>
        ${o.status === 'pending' ? `<button class="btn btn-sm btn-danger" data-act="cancel-order" data-id="${o.id}">取消订单</button>` : ''}
        <button class="btn btn-sm" data-act="order-detail" data-id="${o.id}">查看时间线</button>
      </div>
    </div>`;
  }).join('');

  shell('orders', '我的订单', '状态同步自商家端与骑手端', `
    <div class="row mb-16"><div class="grow"><b style="font-size:15px">共 ${list.length} 笔订单</b>
      <div class="tiny muted">商家出餐后骑手接单，送到你选择的宿舍楼下；送达时核对取餐码。</div></div>
      <button class="btn btn-sm" data-act="refresh-orders">刷新</button></div>
    ${cards || `<div class="card card-pad empty">还没有订单。去「今日方案」选一餐下单吧。</div>`}`, { wide: true, extra: aiChip() });
  startTimer(async () => { const d = await tryApi('/api/orders'); if (d) { S.orders = d.orders || []; renderOrders(); } }, 8000);
}

/* ============================================================ 档案 */
function renderProfile() {
  const p = S.profile || {};
  const tips = (p.tips || []).map((t) => `<div class="tip"><i>✓</i><span>${esc(t)}</span></div>`).join('');
  const warnings = (p.warnings || []).map((t) => `<div class="alert err" style="margin-top:8px">${esc(t)}</div>`).join('');
  const content = `
    <div class="profile-grid">
      <div class="card"><div class="card-h"><h3>体质档案</h3><div class="grow"></div>
        <span class="tag">${esc(p.assessed_at || '')}</span></div>
        <div class="card-b">
          <div class="row gap-16" style="align-items:center;flex-wrap:wrap">
            ${ringHtml(p.score)}
            <div><div class="muted tiny">体质分 · ${esc(p.score_level || '')}</div>
              <div style="font-size:19px;font-weight:700;margin-top:2px">${esc(p.constitution || '')}倾向 · ${esc(p.goal || '')}目标</div>
              <div class="tiny muted mt-4">${esc(p.constitution_desc || '')}</div></div>
          </div>
          <div class="divider"></div>
          <div class="kv">
            <div><div class="k">BMI</div><div class="v">${num(p.bmi, 1)} · ${esc(p.bmi_level || '')}</div></div>
            <div><div class="k">基础代谢</div><div class="v">${num(p.bmr)} kcal</div></div>
            <div><div class="k">每日消耗</div><div class="v">${num(p.tdee)} kcal</div></div>
            <div><div class="k">每日热量目标</div><div class="v">${num(p.kcal_target)} kcal</div></div>
            <div><div class="k">每日蛋白目标</div><div class="v">${num(p.protein_target)} g</div></div>
            <div><div class="k">训练水平</div><div class="v">${esc(p.fitness_level || '')}</div></div>
          </div>
          ${warnings}
          <div class="divider"></div>
          <div class="row"><div class="grow"><b style="font-size:13.5px">AI 解读</b>
            <div class="tiny muted">把数字翻译成能执行的话</div></div>
            <button class="btn btn-soft btn-sm" data-act="profile-read">生成解读</button></div>
          <div id="profile-reading" class="mt-8"></div>
        </div></div>
      <div class="col gap-16">
        <div class="card"><div class="card-h"><h3>本周先做这几件事</h3></div>
          <div class="card-b"><div class="tip-list">${tips || '<div class="empty">暂无建议</div>'}</div></div></div>
        <div class="card"><div class="card-h"><h3>档案操作</h3></div>
          <div class="card-b col gap-8">
            <button class="btn" data-act="re-test">重新做体质检测</button>
            <button class="btn" data-act="logout">退出登录</button>
            <div class="tiny muted mt-8">${esc(p.disclaimer || '')}</div>
          </div></div>
      </div>
    </div>`;
  shell('profile', '我的档案', '体质检测结果与目标', content, { wide: true, extra: aiChip() });
}

/* ============================================================ 商家端 */
async function loadMerchant() {
  const [st, od, di] = await Promise.all([
    tryApi('/api/merchant/stats'), tryApi('/api/merchant/orders'), tryApi('/api/merchant/dishes'),
  ]);
  if (st) S.merchant.stats = st.stats;
  if (od) S.merchant.orders = od.orders || [];
  if (di) S.merchant.dishes = di.dishes || [];
}

async function renderMerchant() {
  if (!S.merchant.stats) await loadMerchant();
  const st = S.merchant.stats || {};
  const orders = S.merchant.orders || [];
  const tab = S.merchant.tab;
  const filtered = tab === 'queue'
    ? orders.filter((o) => ['pending', 'accepted', 'cooking', 'ready'].includes(o.status))
    : (tab === 'done' ? orders.filter((o) => o.status === 'done') : orders);

  const stats = [
    ['今日订单', st.today ?? 0, '单'], ['待接单', st.pending ?? 0, '单'], ['待骑手', st.waiting_rider ?? 0, '单'],
    ['今日成交', '¥' + num(st.today_gmv, 1), ''],
    ['平均出餐', st.avg_prepare_min == null ? '—' : (st.avg_prepare_min < 1 ? '<1 分钟' : st.avg_prepare_min + ' 分钟'), ''],
  ].map(([k, v, u], i) => `<div class="mstat ${i === 1 && st.pending ? 'hot' : ''}"><div class="k">${k}</div><div class="v">${v}<small>${u}</small></div></div>`).join('');

  const cards = filtered.map((o) => {
    const next = { pending: '接单', accepted: '开始制作', cooking: '出餐完成' }[o.status];
    const rider = riderOf(o);
    return `<div class="qcard ${o.status === 'pending' ? 'urgent' : ''}">
      <div><div class="qid">${esc(o.id)}</div><div class="qmeal">${esc(o.meal)} · ${esc(o.canteen)}</div></div>
      <div class="grow">
        <div class="qaddr"><span class="addr-ic">楼</span><b>${esc(o.address || '未填地址')}</b>
          <span class="tiny muted">${esc(o.phone_tail || '')}${o.phone_tail ? ' 尾号' : ''}</span></div>
        <div class="row gap-6 wrap mt-4">${(o.items || []).map((i) => `<span class="oid-chip">${esc(i.name)}${i.window ? ' · ' + esc(i.window) : ''}</span>`).join('')}</div>
        <div class="tiny muted mt-4">${esc(o.created_at)} · 取餐码 ${esc(o.pickup_code)} ${o.note ? ' · 备注：' + esc(o.note) : ''}
          ${rider ? ' · ' + esc(rider) : ''}</div>
      </div>
      <div class="row gap-8"><span class="amt" style="font-size:15px">¥${num(o.amount, 1)}</span>${statusChip(o.status)}
        ${next ? `<button class="btn btn-primary btn-sm" data-act="m-advance" data-id="${o.id}">${next}</button>` : ''}
        ${['pending', 'accepted', 'cooking'].includes(o.status) ? `<button class="btn btn-sm btn-ghost" data-act="m-cancel" data-id="${o.id}">取消</button>` : ''}
      </div></div>`;
  }).join('');

  const dishes = (S.merchant.dishes || []).map((d) => `
    <div class="dish-tile ${d.status === 'off' ? 'off' : ''}">
      <div style="flex:1;min-width:0"><div class="nm">${esc(d.name)}</div><div class="mt">${esc(d.window)} · ¥${num(d.price, 1)} · ${num(d.kcal)} kcal</div></div>
      <button class="switch ${d.status === 'on' ? 'on' : ''}" data-act="m-dish" data-id="${d.id}" data-status="${d.status}" title="上/下架"></button>
    </div>`).join('');

  const tabBtn = (k, label) => `<button class="week-tab ${tab === k ? 'on' : ''}" data-act="m-tab" data-tab="${k}">${label}</button>`;
  const content = `
    <div class="row mb-16" style="justify-content:space-between;flex-wrap:wrap;gap:8px">
      <div><b style="font-size:16px">${esc(S.user.name)}</b><div class="tiny muted">${esc(S.user.shop_id)} · 接单 → 制作 → 出餐完成，出餐后由骑手送到宿舍楼下</div></div>
      <div class="row gap-8"><button class="btn btn-sm" data-act="m-refresh">刷新</button></div>
    </div>
    <div class="mstats">${stats}</div>
    <div class="row mb-12" style="justify-content:space-between;flex-wrap:wrap;gap:8px">
      <div class="week-tabs" style="margin:0">${tabBtn('queue', '待处理')}${tabBtn('done', '已完成')}${tabBtn('all', '全部')}</div>
      <div class="tiny muted">每 6 秒自动刷新 · 共 ${orders.length} 单 · 配送中 ${st.delivering ?? 0} 单</div>
    </div>
    <div class="queue">${cards || '<div class="card card-pad empty">当前没有需要处理的订单。</div>'}</div>
    <div class="card mt-20"><div class="card-h"><h3>菜品上下架</h3><span class="sub">下架后不会进入方案候选</span></div>
      <div class="card-b"><div class="dish-grid">${dishes || '<div class="empty">暂无菜品</div>'}</div></div></div>`;

  if (S.merchant.stats) {
    // 商家端使用独立布局（侧栏只有工作台）
    $('#root').innerHTML = `
    <div class="shell">
      <aside class="side">
        <div class="brand"><span class="logo" style="width:30px;height:30px;border-radius:9px;font-size:13px">食</span>
          <span>商家工作台<small>${esc(S.user.name)}</small></span></div>
        <nav class="nav"><button class="on"><span class="ic">单</span>订单与出餐</button></nav>
        <div class="user"><div class="nm">${esc(S.user.name)}</div><div class="id">${esc(S.user.shop_id)}</div>
          <div class="act"><button data-act="logout">退出登录</button></div></div>
        <div class="side-note">学生下单 → 接单 → 制作<br>出餐完成 → 骑手接单配送<br>商家不再负责送达</div>
      </aside>
      <div class="main">
        <div class="topbar"><div><h2>商家工作台</h2><div class="crumb">订单、出餐与菜品管理</div></div><div class="grow"></div>
          <div class="meta"><span class="chip ${st.pending ? 'warn' : 'ok'}">${st.pending ? st.pending + ' 单待接' : '暂无待接单'}</span>
          <span class="chip ${st.waiting_rider ? 'brand' : ''}">${st.waiting_rider ? st.waiting_rider + ' 单等骑手' : '无待取餐'}</span></div></div>
        <div class="view view-wide">${content}</div>
      </div>
    </div>`;
  } else {
    $('#root').innerHTML = `<div class="view center" style="padding-top:18vh"><div class="spinner"></div><div class="mt-12 muted">正在加载工作台…</div></div>`;
  }
  markEnter($('#root .view'), 'merchant-' + tab);
  startTimer(async () => { await loadMerchant(); renderMerchant(); }, 6000);
}

/* ============================================================ 骑手端 */
async function loadRider() {
  const [st, od] = await Promise.all([tryApi('/api/rider/stats'), tryApi('/api/rider/orders')]);
  if (st) S.rider.stats = st.stats;
  if (od) {
    S.rider.available = od.available || [];
    S.rider.active = od.active || [];
    S.rider.done = od.done || [];
  }
}

function riderOrderById(id) {
  return [...(S.rider.available || []), ...(S.rider.active || []), ...(S.rider.done || [])]
    .find((o) => o.id === id);
}

function riderAddr(o, big) {
  return `<div class="${big ? 'rider-addr' : 'qaddr'}"><span class="addr-ic">楼</span>
    <b>${esc(o.address || '未填地址')}</b>
    ${o.phone_tail ? `<span class="tiny muted">尾号 ${esc(o.phone_tail)}</span>` : ''}</div>`;
}

async function renderRider() {
  if (!S.rider.stats) await loadRider();
  const st = S.rider.stats || {};
  const tab = S.rider.tab || 'available';
  const groups = { available: S.rider.available || [], active: S.rider.active || [], done: S.rider.done || [] };
  const list = groups[tab] || [];

  const stats = [
    ['待抢单', st.available ?? 0, '单'], ['配送中', st.active ?? 0, '单'],
    ['今日送达', st.today_done ?? 0, '单'], ['今日配送费', '¥' + num(st.today_income, 1), ''],
    ['平均送达', st.avg_deliver_min == null ? '—' : (st.avg_deliver_min < 1 ? '<1 分钟' : st.avg_deliver_min + ' 分钟'), ''],
  ].map(([k, v, u], i) => `<div class="mstat ${i === 0 && st.available ? 'hot' : ''}"><div class="k">${k}</div><div class="v">${v}<small>${u}</small></div></div>`).join('');

  const cards = list.map((o) => {
    const items = (o.items || []).map((i) => `<span class="oid-chip">${esc(i.name)}${i.window ? ' · ' + esc(i.window) : ''}</span>`).join('');
    if (tab === 'available') {
      return `<div class="qcard urgent rider-card">
        <div><div class="qid">${esc(o.id)}</div><div class="qmeal">${esc(o.meal)} · ${esc(o.canteen)}</div></div>
        <div class="grow">
          ${riderAddr(o, false)}
          <div class="row gap-6 wrap mt-4">${items}</div>
          <div class="tiny muted mt-4">取餐码 ${esc(o.pickup_code)} · ${esc(o.created_at)} 出餐${o.note ? ' · 备注：' + esc(o.note) : ''}</div>
        </div>
        <div class="rider-pay"><b>¥${num(o.delivery_fee, 1)}</b><span>配送费</span></div>
        <button class="btn btn-primary btn-sm" data-act="r-accept" data-id="${o.id}">接单</button>
      </div>`;
    }
    if (tab === 'active') {
      return `<div class="qcard rider-card">
        <div><div class="qid">${esc(o.id)}</div><div class="qmeal">${esc(o.meal)} · ${esc(o.canteen)}</div></div>
        <div class="grow">
          ${riderAddr(o, true)}
          <div class="tiny muted mt-4">${statusChip(o.status)} 取餐码 ${esc(o.pickup_code)} · ${esc(o.timeline.length ? o.timeline[o.timeline.length - 1].text : '')}</div>
        </div>
        <div class="rider-pay"><b>¥${num(o.delivery_fee, 1)}</b><span>配送费</span></div>
        <div class="row gap-8">
          ${o.status === 'rider_taken' ? `<button class="btn btn-primary btn-sm" data-act="r-pickup" data-id="${o.id}">已取餐，开始配送</button>` : ''}
          ${o.status === 'picked' ? `<button class="btn btn-primary btn-sm" data-act="r-deliver" data-id="${o.id}">确认送达楼下</button>` : ''}
          <button class="btn btn-sm btn-ghost" data-act="r-detail" data-id="${o.id}">时间线</button>
        </div>
      </div>`;
    }
    return `<div class="qcard rider-card done">
      <div><div class="qid">${esc(o.id)}</div><div class="qmeal">${esc(o.meal)} · ${esc(o.canteen)}</div></div>
      <div class="grow">${riderAddr(o, false)}
        <div class="tiny muted mt-4">送达时间 ${esc(o.updated_at)} · 取餐码 ${esc(o.pickup_code)}</div></div>
      <div class="rider-pay"><b>¥${num(o.delivery_fee, 1)}</b><span>配送费</span></div>
      <button class="btn btn-sm btn-ghost" data-act="r-detail" data-id="${o.id}">时间线</button>
    </div>`;
  }).join('');

  const tabBtn = (k, label) => `<button class="week-tab ${tab === k ? 'on' : ''}" data-act="r-tab" data-tab="${k}">${label}${k === 'available' && st.available ? ` · ${st.available}` : (k === 'active' && st.active ? ` · ${st.active}` : '')}</button>`;
  const empty = { available: '暂时没有可抢的订单，等商家出餐后这里会出现。', active: '没有正在配送的订单。', done: '还没有送达记录。' }[tab];

  const content = `
    <div class="rider-hero">
      <div>
        <div class="k">RIDER · ${esc(S.user.sid)}</div>
        <h1>出餐了就<em>抢单</em>，送到楼下再点送达。</h1>
        <p>配送范围：学苑1–5号楼、紫藤1–6号楼。每单配送费 ¥${num((S.meta && S.meta.delivery_fee) || 2, 1)}，只送到楼栋门口，不送上楼。</p>
      </div>
      <div class="rider-badge"><span class="logo" style="width:34px;height:34px;border-radius:10px;font-size:14px">骑</span>
        <div><b>${esc(S.user.name)}</b><div class="tiny muted">${esc(S.user.sid)} · 今日 ¥${num(st.today_income, 1)}</div></div></div>
    </div>
    <div class="mstats">${stats}</div>
    <div class="row mb-12" style="justify-content:space-between;flex-wrap:wrap;gap:8px">
      <div class="week-tabs" style="margin:0">${tabBtn('available', '待抢单')}${tabBtn('active', '配送中')}${tabBtn('done', '已完成')}</div>
      <div class="row gap-8"><button class="btn btn-sm" data-act="r-refresh">刷新</button>
        <span class="tiny muted" style="align-self:center">每 6 秒自动刷新</span></div>
    </div>
    <div class="queue">${cards || `<div class="card card-pad empty">${esc(empty)}</div>`}</div>`;

  $('#root').innerHTML = `
  <div class="shell">
    <aside class="side">
      <div class="brand"><span class="logo" style="width:30px;height:30px;border-radius:9px;font-size:13px">骑</span>
        <span>骑手工作台<small>${esc(S.user.name)}</small></span></div>
      <nav class="nav"><button class="on"><span class="ic">送</span>抢单与配送${st.available ? `<span class="tag warn" style="margin-left:auto">${st.available}</span>` : ''}</button></nav>
      <div class="user"><div class="nm">${esc(S.user.name)}</div><div class="id">${esc(S.user.sid)} · 校园配送</div>
        <div class="act"><button data-act="logout">退出登录</button></div></div>
      <div class="side-note">商家出餐后抢单<br>到店取餐 → 送到宿舍楼下<br>当面核对取餐码再点送达</div>
    </aside>
    <div class="main">
      <div class="topbar"><div><h2>骑手工作台</h2><div class="crumb">抢单 · 取餐 · 送达宿舍楼下</div></div>
        <div class="grow"></div><div class="meta">
          <span class="chip ${st.available ? 'warn' : 'ok'}">${st.available ? st.available + ' 单可抢' : '暂无可抢单'}</span>
          <span class="chip ${st.active ? 'purple' : ''}">${st.active ? st.active + ' 单配送中' : '无配送中'}</span></div></div>
      <div class="view view-wide">${content}</div>
    </div>
  </div>`;
  markEnter($('#root .view'), 'rider-' + tab);
  startTimer(async () => { await loadRider(); renderRider(); }, 6000);
}

/* ============================================================ 事件总线 */
document.addEventListener('click', async (e) => {
  const t = e.target.closest('[data-act]');
  if (!t) {
    if (e.target.closest && e.target.closest('.modal-mask') && !e.target.closest('.modal')) closeModal();
    return;
  }
  const act = t.dataset.act;
  console.log('[act]', act, BUILD);
  const meal = t.dataset.meal;

  try {
    if (act === 'modal-close') return closeModal();
    if (act === 'nav') return go('#/app/' + t.dataset.page);
    if (act === 'logout') { await tryApi('/api/auth/logout', {}, 'POST'); S.user = null; S.profile = null; S.plan = null; S.orders = []; S.rider = { tab: 'available', stats: null, available: [], active: [], done: [] }; location.hash = '#/login'; render(); return; }
    if (act === 'open-settings') return openSettings();

    /* 问卷 */
    if (act === 'quiz-opt') {
      const q = S.quiz.questions[S.quiz.i];
      S.quiz.answers[q.id] = t.dataset.val;
      if (S.quiz.i < S.quiz.questions.length - 1) { S.quiz.i += 1; renderQuiz(); } else renderQuiz();
      return;
    }
    if (act === 'quiz-multi') {
      const q = S.quiz.questions[S.quiz.i];
      const arr = Array.isArray(S.quiz.answers[q.id]) ? S.quiz.answers[q.id] : [];
      const v = t.dataset.val;
      S.quiz.answers[q.id] = arr.includes(v) ? arr.filter((x) => x !== v) : arr.concat(v);
      renderQuiz(); return;
    }
    if (act === 'quiz-next') return quizNext();
    if (act === 'quiz-prev') { S.quiz.i = Math.max(0, S.quiz.i - 1); return renderQuiz(); }
    if (act === 'quiz-submit') return quizSubmit();
    if (act === 'quiz-demo') { fillDemoQuiz(); return renderQuiz(); }

    /* 方案 */
    if (act === 'gen-plan') {
      if (S.busy) return;
      S.busy = true; toast('正在重新生成方案…');
      const d = await api('/api/plan/generate', {});
      S.plan = d.plan; S.review = null; S.busy = false;
      toast('新方案已生成', 'ok'); renderPlan(); return;
    }
    if (act === 'toggle-detail') { const el = $('#detail-' + meal); if (el) el.classList.toggle('hidden'); return; }
    if (act === 'shuffle') {
      const d = await api(`/api/plan/${S.plan.id}/shuffle`, { meal });
      S.plan.meals[meal] = d.meal; S.review = null; toast('已切换到备选方案'); renderPlan(); return;
    }
    if (act === 'order') return orderModal(meal);
    if (act === 'review') {
      if (S.busy) return; S.busy = true;
      t.disabled = true; t.textContent = '生成中…'; setThinking(t);
      const d = await api('/api/ai/plan-review', { plan_id: S.plan.id, force: true });
      S.review = d.review; S.review.fresh = true; S.busy = false; renderPlan();
      if (S.review.error) toast('大模型调用失败，已回退规则摘要', 'err');
      return;
    }
    if (act === 'ai-plan') {
      const text = ($('#ai-text') || {}).value || '';
      if (!text.trim()) return toast('先输入一句需求', 'err');
      if (S.busy) return; S.busy = true;
      t.disabled = true; t.textContent = '解析并生成…';
      const d = await api('/api/ai/plan', { text });
      S.plan = d.plan; S.review = null; S.busy = false;
      toast((d.parsed.source === 'llm' ? 'AI 解析：' : '规则解析：') + (d.parsed.reply || '已生成方案'), 'ok');
      renderPlan(); return;
    }
    if (act === 'order-confirm') {
      const note = ($('#order-note') || {}).value || '';
      const building = ($('#order-building') || {}).value || '';
      const room = (($('#order-room') || {}).value || '').trim();
      const phone = (($('#order-phone') || {}).value || '').trim();
      if (!/^\d{1,5}$/.test(room)) return toast('请填写房间号，例如 412', 'err');
      if (phone && !/^\d{1,4}$/.test(phone)) return toast('手机尾号需为 1–4 位数字', 'err');
      const d = await api('/api/orders', { plan_id: S.plan.id, meal, note, building, room, phone_tail: phone });
      closeModal();
      S.orders = (await tryApi('/api/orders')).orders || S.orders;
      S.user.dorm = building;
      if (phone) S.user.phone_tail = phone;
      toast('下单成功：出餐后骑手送到 ' + building + ' 楼下', 'ok');
      confetti();
      go('#/app/orders'); return;
    }
    if (act === 'cancel-order') {
      const d = await api(`/api/orders/${t.dataset.id}/cancel`, {});
      S.orders = (await tryApi('/api/orders')).orders || []; toast('订单已取消'); renderOrders(); return;
    }
    if (act === 'refresh-orders') { S.orders = (await tryApi('/api/orders')).orders || []; return renderOrders(); }
    if (act === 'order-detail') {
      const o = (S.orders || []).find((x) => x.id === t.dataset.id);
      if (o) openModal({ title: '订单时间线', sub: o.id, body: timelineHtml(o) });
      return;
    }

    /* 健身 */
    if (act === 'fit-today') {
      const d = await api('/api/fitness/today', { mode: t.dataset.mode });
      S.fitToday = d;
      const label = t.dataset.mode === 'auto' ? '按饮食自动' : (t.dataset.mode === 'up' ? '加量' : '减量');
      toast('今日训练已更新（' + label + '）', 'ok');
      return renderFitness();
    }
    if (act === 'week') { S.week = Number(t.dataset.week); return renderFitness(); }
    if (act === 'day-detail') {
      const f = S.plan.fitness; const w = f.weeks.find((x) => x.week === Number(t.dataset.week));
      const d = w.days.find((x) => x.day === Number(t.dataset.day));
      return openModal({ title: `${d.label} · ${d.title}`, sub: `${d.type} · ${d.minutes} 分钟 · ${d.intensity}`, wide: true, body: dayDetailHtml(d, w.week) });
    }
    if (act === 'checkin') {
      const week = Number(t.dataset.week), day = Number(t.dataset.day);
      const rpe = Number(prompt('这次训练的主观强度 RPE（1–10，6 表示还有余力）', '6') || 6);
      await api('/api/fitness/checkin', { plan_id: S.plan.id, week, day, rpe });
      const rep = await tryApi('/api/fitness/report');
      if (rep) { S.report = rep.report; S.checkins = rep.checkins || []; }
      toast('打卡成功', 'ok'); confetti(window.innerWidth * 0.5, 150, 24); renderFitness(); return;
    }
    if (act === 'coach-ask') {
      const q = ($('#coach-q') || {}).value || '';
      if (!q.trim()) return toast('先输入问题', 'err');
      t.disabled = true; t.textContent = '思考中…';
      const d = await api('/api/ai/coach', { question: q });
      S.coach.unshift(d.answer); renderFitness();
      if (d.answer.error) toast('大模型调用失败，已回退规则回答', 'err');
      return;
    }

    /* 档案 */
    if (act === 'profile-read') {
      t.disabled = true; t.textContent = '解读中…';
      const d = await api('/api/ai/profile-read', {});
      const box = $('#profile-reading');
      if (box) box.innerHTML = `<div class="ai-card" style="margin:0"><div class="ai-h"><span class="ai-ic">AI</span><b>AI 解读</b><span class="tag ${d.reading.source === 'llm' ? 'purple' : 'blue'}">${d.reading.source === 'llm' ? '大模型' : '规则'}</span></div><div class="ai-body">${esc(d.reading.text)}</div></div>`;
      t.disabled = false; t.textContent = '重新解读'; return;
    }
    if (act === 're-test') { S.quiz.i = 0; S.profile = null; return go('#/quiz'); }

    /* 商家 */
    if (act === 'm-tab') { S.merchant.tab = t.dataset.tab; return renderMerchant(); }
    if (act === 'm-refresh') { await loadMerchant(); return renderMerchant(); }
    if (act === 'm-advance') {
      const d = await api(`/api/merchant/orders/${t.dataset.id}/advance`, { action: 'next' });
      const label = (STATUS[d.order.status] || [d.order.status])[0];
      toast('订单状态：' + label + (d.order.status === 'ready' ? '，等待骑手接单' : ''), 'ok');
      await loadMerchant(); return renderMerchant();
    }
    if (act === 'm-cancel') {
      if (!confirm('确认取消这笔订单？')) return;
      await api(`/api/merchant/orders/${t.dataset.id}/advance`, { action: 'cancel' });
      toast('订单已取消'); await loadMerchant(); return renderMerchant();
    }
    if (act === 'm-dish') {
      const next = t.dataset.status === 'on' ? 'off' : 'on';
      await api(`/api/merchant/dishes/${t.dataset.id}`, { status: next });
      await loadMerchant(); return renderMerchant();
    }

    /* 骑手 */
    if (act === 'r-tab') { S.rider.tab = t.dataset.tab; return renderRider(); }
    if (act === 'r-refresh') { await loadRider(); return renderRider(); }
    if (act === 'r-accept') {
      const d = await api(`/api/rider/orders/${t.dataset.id}/accept`, {});
      toast('接单成功，请到 ' + d.order.canteen + ' 取餐', 'ok');
      S.rider.tab = 'active'; await loadRider(); return renderRider();
    }
    if (act === 'r-pickup') {
      const d = await api(`/api/rider/orders/${t.dataset.id}/pickup`, {});
      toast('已取餐，正在送往 ' + d.order.address, 'ok');
      await loadRider(); return renderRider();
    }
    if (act === 'r-deliver') {
      const o = riderOrderById(t.dataset.id) || {};
      if (!confirm('确认已送到 ' + (o.address || '宿舍楼下') + ' 楼下？')) return;
      const d = await api(`/api/rider/orders/${t.dataset.id}/deliver`, {});
      toast('已送达，配送费 ¥' + num(d.order.delivery_fee, 1) + ' 已入账', 'ok');
      confetti(window.innerWidth * 0.5, 150, 26);
      await loadRider(); return renderRider();
    }
    if (act === 'r-detail') {
      const o = riderOrderById(t.dataset.id);
      if (o) openModal({ title: '配送时间线', sub: o.id + ' · ' + (o.address || ''), body: timelineHtml(o) });
      return;
    }

    /* 设置 */
    if (act === 'settings-save') return saveSettings();
    if (act === 'settings-models') return loadModelList(t);
    if (act === 'settings-test') return testSettings();
    if (act === 'settings-clear') {
      if (!confirm('确认清除本机保存的 API Key？清除后回退规则引擎。')) return;
      const d = await api('/api/settings/llm', { clear_key: true });
      S.settings = d; S.ai = d.ai; toast('已清除 Key，回退规则引擎', 'ok'); closeModal();
      if (S.user && S.user.role !== 'student') renderPlan();
      return;
    }
    if (act === 'settings-reset') {
      $('#set-preset').value = 'deepseek'; $('#set-base').value = 'https://api.deepseek.com/v1'; $('#set-model').value = 'deepseek-chat'; return;
    }
    if (act === 'settings-preset') {
      const pre = (S.settings.config.presets || []).find((p) => p.id === t.dataset.preset);
      if (pre) { $('#set-base').value = pre.base_url; $('#set-model').value = pre.model; $('#set-preset').value = pre.id; }
      return;
    }
  } catch (err) {
    toast(err.message || '操作失败', 'err');
    S.busy = false;
    if (act === 'gen-plan' && S.plan) renderPlan();
  }
});

function timelineHtml(o) {
  const rows = (o.timeline || []).map((x) => `<div class="check-row" style="padding:6px 0;border-bottom:1px dashed var(--line-2)">
    <span class="st" style="color:var(--brand)">●</span><span style="flex:1">${esc(x.text)}</span>
    <span class="tiny muted">${esc(x.t)}</span></div>`).join('');
  return `<div class="row gap-8 mb-12">${statusChip(o.status)}<span class="tiny muted">取餐码 ${esc(o.pickup_code)}</span></div>
    <div class="check-list">${rows}</div>`;
}

function dayDetailHtml(d, week) {
  if (d.type === '休息') return `<div class="empty">${esc(d.note || '休息日')}</div>`;
  const blocks = (d.blocks || []).map((b) => `
    <div style="padding:12px 0;border-bottom:1px solid var(--line-2)">
      <div class="row"><b style="font-size:13.5px">${esc(b.name)}</b><span class="tag">${esc(b.part)}</span>
        <div class="grow"></div><span class="chip">${b.sets} 组 × ${esc(b.amount)}</span><span class="tiny muted">组间 ${b.rest}s · RPE ${b.rpe}</span></div>
      <div class="tiny muted mt-4">要领：${esc((b.cues || []).join('；'))}</div>
      <div class="tiny" style="color:var(--bad);margin-top:3px">常见错误：${esc((b.mistakes || []).join('；'))}</div>
      <div class="tiny muted mt-3">替代动作：${esc(b.alt || '—')} ${b.swapped_from ? `<span class="tag warn">已从 ${esc(b.swapped_from)} 替换</span>` : ''}</div>
    </div>`).join('');
  return `<div class="row gap-8 mb-12"><span class="chip">第 ${week} 周</span><span class="chip">${esc(d.type)}</span>
      <span class="chip">${d.minutes} 分钟</span><span class="chip">约 ${d.kcal} kcal</span><span class="chip">${esc(d.intensity)}</span></div>
    <div class="tiny muted mb-8">热身：${(d.warmup || []).map((w) => esc(w.name + ' ' + w.minutes + ' 分钟')).join('；')}</div>
    ${blocks}
    <div class="tiny muted mt-8">放松：${(d.cooldown || []).map((w) => esc(w.name + ' ' + w.minutes + ' 分钟')).join('；')}</div>`;
}

async function orderModal(meal) {
  const m = S.plan.meals[meal];
  if (!m || !m.available) return toast('这一餐没有可用方案', 'err');
  const fee = Number((S.meta && S.meta.delivery_fee) || 2);
  const items = m.dishes.map((d) => `<div class="row" style="padding:5px 0;border-bottom:1px dashed var(--line-2)">
    <span style="flex:1">${esc(d.name)}<span class="tiny muted" style="margin-left:6px">${esc(d.window)}</span></span>
    <span class="mono">¥${num(d.price, 1)}</span></div>`).join('');
  openModal({
    title: `确认下单 · ${meal}`, sub: `${S.plan.canteen} · 送到宿舍楼下 · 模拟支付`, body: `
      <div class="addr-box">
        <div class="addr-title"><span class="addr-ic">楼</span><b>送到哪栋宿舍楼下</b></div>
        <div class="grid-2 mt-8">
          <div class="field"><label>楼栋</label><select class="input" id="order-building">${dormOptions(defaultBuilding())}</select></div>
          <div class="field"><label>房间号</label><input class="input" id="order-room" inputmode="numeric" maxlength="5" value="${esc(lastRoom())}" placeholder="例如 412"></div>
        </div>
        <div class="field mt-8"><label>手机尾号（送达核对，选填）</label><input class="input" id="order-phone" inputmode="numeric" maxlength="4" value="${esc((S.user && S.user.phone_tail) || '')}" placeholder="例如 8899"></div>
        <div class="tiny muted">骑手会送到楼栋门口，请到楼下取餐；送达时和骑手核对取餐码。</div>
      </div>
      <div class="mt-12">${items}</div>
      <div class="fee-box mt-12">
        <div class="row"><span class="grow">菜品</span><span>¥${num(m.price, 1)}</span></div>
        <div class="row"><span class="grow">配送费</span><span>¥${num(fee, 1)}</span></div>
        <div class="row fee-total"><span class="grow">合计</span><b>¥${num(Number(m.price) + fee, 1)}</b></div>
      </div>
      <div class="field mt-12"><label>备注（选填）</label><input class="input" id="order-note" maxlength="60" placeholder="例如：少放盐、不要香菜"></div>`,
    foot: `<button class="btn" data-act="modal-close">取消</button><button class="btn btn-primary" data-act="order-confirm" data-meal="${meal}">确认下单（模拟支付）</button>`,
  });
}

/* ============================================================ BYOK 设置 */
async function openSettings() {
  const d = await tryApi('/api/settings/llm');
  if (!d) return toast('设置加载失败', 'err');
  S.settings = d;
  const c = d.config;
  openModal({
    title: '大模型设置（BYOK）', sub: `Key 仅保存在本机 data/llm_config.json，只发送到你的 BaseURL · JS ${BUILD}`, body: `
      <div class="row gap-8 mb-12">
        <span class="chip ${c.available ? 'ok' : 'warn'}">${c.available ? '已启用，可用大模型' : '未配置 Key，当前回退规则引擎'}</span>
        <span class="tiny muted">${esc(c.note)}</span>
      </div>
      <div class="grid-2">
        <div class="field"><label>服务商预设</label><select class="input" id="set-preset">
          ${(c.presets || []).map((p) => `<option value="${p.id}" ${p.id === c.preset ? 'selected' : ''}>${esc(p.label)}</option>`).join('')}
        </select></div>
        <div class="field"><label>模型名</label><input class="input" id="set-model" list="set-model-list" value="${esc(c.model)}" placeholder="deepseek/deepseek-v4.1-flash"><datalist id="set-model-list"></datalist></div>
      </div>
      <div class="field mt-12"><label>BaseURL（OpenAI 兼容）</label><input class="input" id="set-base" value="${esc(c.base_url)}" placeholder="https://api.deepseek.com/v1"></div>
      <div class="field mt-12"><label>API Key ${c.api_key_set ? `（已保存：${esc(c.api_key_masked)}，留空不修改）` : ''}</label>
        <input class="input" id="set-key" type="password" placeholder="${c.api_key_set ? '留空则保留原 Key' : 'sk-…'}" autocomplete="off"></div>
      <div class="grid-2 mt-12">
        <div class="field"><label>温度（0–1）</label><input class="input" id="set-temp" type="number" step="0.1" min="0" max="1" value="${c.temperature}"></div>
        <div class="field"><label>最大输出 tokens</label><input class="input" id="set-max" type="number" min="100" max="4000" value="${c.max_tokens}"></div>
      </div>
      <div class="divider"></div>
      <div class="row"><div class="grow"><b style="font-size:13px">连通性测试</b><div class="tiny muted" id="test-result">保存后可发一条 20 token 的短请求验证</div></div>
        <button class="btn btn-sm" data-act="settings-models">拉取模型列表</button>
        <button class="btn btn-sm" data-act="settings-test">测试连接</button>
        <button class="btn btn-sm" data-act="settings-clear">清除 Key</button></div>`,
    foot: `<button class="btn" data-act="settings-reset">恢复默认</button>
      <div class="grow"></div><button class="btn" data-act="modal-close">取消</button>
      <button class="btn btn-primary" data-act="settings-save">保存配置</button>`,
  });
  $('#set-preset').addEventListener('change', (e) => {
    const pre = (c.presets || []).find((p) => p.id === e.target.value);
    if (pre) { $('#set-base').value = pre.base_url; $('#set-model').value = pre.model; }
  });
}

async function saveSettings() {
  const body = {
    preset: $('#set-preset').value, base_url: $('#set-base').value.trim(),
    model: $('#set-model').value.trim(), api_key: $('#set-key').value.trim(),
    temperature: Number($('#set-temp').value || 0.4), max_tokens: Number($('#set-max').value || 700),
  };
  try {
    const d = await api('/api/settings/llm', body);
    S.settings = d; S.ai = d.ai;
    toast('配置已保存', 'ok'); closeModal();
    if (S.user && S.user.role !== 'merchant') renderPlan();
  } catch (err) { toast(err.message, 'err'); }
}

async function loadModelList(btn) {
  const label = btn ? btn.textContent : '';
  if (btn) { btn.disabled = true; btn.textContent = '拉取中…'; }
  const box = $('#test-result');
  try {
    const d = await api('/api/settings/llm/models', {
      base_url: $('#set-base').value.trim(), api_key: $('#set-key').value.trim(),
    });
    const ids = d.models || [];
    $('#set-model-list').innerHTML = ids.map((m) => `<option value="${esc(m)}"></option>`).join('');
    if (box) box.innerHTML = `<span style="color:var(--ok)">✓ 共 ${ids.length} 个模型，点「模型名」输入框可直接选</span>`;
  } catch (err) {
    if (box) box.innerHTML = `<span style="color:var(--bad)">✕ ${esc(err.message)}</span>`;
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = label; }
  }
}

async function testSettings() {
  const box = $('#test-result');
  box.textContent = '测试中…';
  try {
    const d = await api('/api/settings/llm/test', {});
    box.innerHTML = `<span style="color:var(--ok)">✓ 连通正常（${d.ms} ms）：${esc(d.reply || '')}</span>`;
  } catch (err) { box.innerHTML = `<span style="color:var(--bad)">✕ ${esc(err.message)}</span>`; }
}

/* ============================================================ 演示答案 */
function fillDemoQuiz() {
  S.quiz.answers = {
    sex: '男', height: '175', weight: '70', age: '20',
    activity: '轻度（偶尔走动）', exercise: '1–2 次', regular: '一般',
    sleep: '一般，偶尔熬夜', temperature: '都还好', energy: '一般',
    goal: '减脂（降体重降体脂）', taste: '清淡', avoid: ['香菜'],
    budget: '12', canteen: '楠苑', dorm: '学苑3号楼', phone_tail: '8899',
  };
}

window.addEventListener('error', (e) => console.error('[js-error]', e.message));
window.addEventListener('unhandledrejection', (e) => console.error('[js-reject]', e.reason && e.reason.message));

/* ============================================================ 启动 */
async function boot() {
  S.meta = await tryApi('/api/meta');
  const set = await tryApi('/api/settings/llm');
  if (set) { S.settings = set; S.ai = set.ai || { available: set.config.available }; }
  const me = await tryApi('/api/me');
  if (me && me.user) {
    S.user = me.user; S.profile = me.profile || null;
    if (S.user.role === 'student') {
      await loadPlan();
      const od = await tryApi('/api/orders'); if (od) S.orders = od.orders || [];
    }
  }
  if (!S.user) { location.hash = '#/login'; renderLogin(); }
  else if (S.user.role === 'merchant') { await loadMerchant(); location.hash = '#/merchant'; renderMerchant(); }
  else if (S.user.role === 'rider') { await loadRider(); location.hash = '#/rider'; renderRider(); }
  else if (!S.profile) { location.hash = '#/quiz'; loadQuiz(); }
  else {
    const h = location.hash || '';
    if (/^#\/app\/(plan|fitness|orders|profile)$/.test(h)) render();
    else { location.hash = '#/app/plan'; render(); }
  }
}

initMotion();
boot();
